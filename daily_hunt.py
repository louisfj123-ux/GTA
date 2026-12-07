#!/usr/bin/env python3
"""daily_hunt.py - find trending Twitch clips and turn them into TikToks.

Three steps, with a human (or Claude) review between prepare and render:

  python daily_hunt.py discover --work work/2026-11-26 --history history.json
      Top clips for a game over the last day, ranked by view velocity,
      English only, not already used. -> work/candidates.json

  python daily_hunt.py prepare --work work/2026-11-26
      For each candidate: download, transcribe (words.json), detect the
      facecam, and write review images:
        <slug>/sheet.jpg    one frame per second, to check content
        <slug>/layout.jpg   one frame of the vertical layout, to check the facecam crop
        <slug>/grid.jpg     a full frame with yellow lines every 120 px (1920x1080 coords),
                            to measure a facecam box by eye when detection is wrong
      -> work/review.json (transcript text, facecam box, paths)

  python daily_hunt.py render --work work/2026-11-26 --picks picks.json
      picks.json: [{"slug": ..., "hook": "...", "post_caption": "...",
                    "facecam": [x,y,w,h] | null, "cover": [x,y,w,h] | null,
                    "start": s, "end": s}, ...]
      Renders each pick as a captioned, branded 9:16 video, compressed to
      fit the delivery page. -> work/final/*.mp4 + work/final/manifest.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import math
import subprocess
import sys
from pathlib import Path

import clip_agent as ca

ROOT = Path(__file__).resolve().parent
LOGO = ROOT / "assets" / "logo.webp"
MAX_UPLOAD_BYTES = 14 * 1024 * 1024   # artifact assets accept up to 15 MB


# --------------------------------------------------------------------------- #
# discover
# --------------------------------------------------------------------------- #
CLIPS_QUERY = """query($game: String!, $first: Int!, $period: ClipsPeriod!) {
  game(name: $game) {
    clips(first: $first, criteria: {period: $period, sort: VIEWS_DESC}) {
      edges { node {
        slug title viewCount createdAt durationSeconds language url
        broadcaster { login displayName }
        video { id } videoOffsetSeconds
      } }
    }
  }
}"""


CHANNEL_CLIPS_QUERY = """query($login: String!, $period: ClipsPeriod!) {
  user(login: $login) {
    clips(first: 50, criteria: {period: $period, sort: VIEWS_DESC}) {
      edges { node {
        slug title viewCount createdAt durationSeconds language url
        broadcaster { login displayName }
        game { name }
        video { id } videoOffsetSeconds
      } }
    }
  }
}"""


def read_channels(spec: str) -> list[str]:
    """Comma-separated logins, or a path to a file with one login per line (# comments)."""
    path = Path(spec)
    if not path.exists() and (ROOT / spec).exists():
        path = ROOT / spec
    if path.exists():
        lines = path.read_text().splitlines()
        return [l.split("#")[0].strip().lower() for l in lines if l.split("#")[0].strip()]
    return [c.strip().lower() for c in spec.split(",") if c.strip()]


def gql_query(query: str, variables: dict, attempts: int = 5) -> dict:
    """Twitch's GQL sometimes answers "service error"; retry with backoff."""
    import time
    for i in range(attempts):
        resp = ca._gql({"query": query, "variables": variables})
        if not resp.get("errors") and resp.get("data"):
            return resp["data"]
        if i == attempts - 1:
            raise RuntimeError(f"Twitch GQL error: {resp.get('errors')}")
        time.sleep(3 * 2 ** i)


def load_campaign(spec: str | None) -> dict:
    """Campaign profile (campaigns/*.json): source channel, branding and caption rules."""
    if not spec:
        return {}
    path = Path(spec)
    if not path.exists():
        path = ROOT / spec
    return {**json.loads(path.read_text(encoding="utf-8")), "_path": str(path)}


def score_vods(args, work: Path, history: set, vods: list[dict]) -> list[dict]:
    """Score long videos (Kick VODs, YouTube videos/streams) and return their top unused moments."""
    out = []
    for v in vods:
        print(f"Scoring {v['url']}  '{v['title'][:60]}'  {ca.hms(v['duration'] or 0)}")
        scan = ca.parse_args(["--vod", v["url"], "--channel", v["channel"], "--dry-run", "--style", args.style,
                              "--num-clips", str(args.n * 2), "--clip-length", str(args.clip_length),
                              "--output", str(work / "scan")])
        try:
            highlights = ca.run(scan)
        except (Exception, SystemExit) as e:
            print(f"  skipped: {e}")
            continue
        for h in highlights:
            slug = f"{v['platform']}-{v['id'][:11]}-{int(h.peak) // 60:04d}"   # one moment per video minute
            if slug in history:
                continue
            out.append({
                "slug": slug, "platform": v["platform"], "url": v["url"], "title": v["title"],
                "broadcaster": {"login": v["channel"], "displayName": v.get("display") or v["channel"]},
                "start": h.start, "end": h.end, "peak": h.peak, "timestamp": h.timestamp,
                "score": h.score, "viewCount": h.score, "velocity": h.score, "chat_msgs": h.chat_msgs,
                "top_words": h.top_words, "durationSeconds": round(h.end - h.start),
                "ageHours": None, "vodStarted": v.get("start_time", ""),
            })
    return out


def write_candidates(work: Path, out: list[dict], n: int) -> None:
    out.sort(key=lambda c: c["score"], reverse=True)
    picked = out[:n]
    (work / "candidates.json").write_text(json.dumps(picked, indent=1, ensure_ascii=False))
    print(f"{len(picked)} candidates -> {work / 'candidates.json'}")
    for c in picked:
        print(f"  score {c['score']:6.2f}  chat {c['chat_msgs']:>4}  {c['timestamp']}  {c['slug']}  "
              f"{' '.join(c['top_words'])}")


def kick_vods(channel: str, n: int, display: str | None = None, category: str | None = None) -> list[dict]:
    import kick

    vods = kick.latest_vods(channel, n + 3)
    if category:
        vods = [v for v in vods if not v["categories"] or any(category in c.lower() for c in v["categories"])]
    print(f"kick.com/{channel}: {len(vods)} recent VODs")
    return [{"id": v["uuid"], "platform": "kick", "url": v["url"], "title": v["title"], "duration": v["duration"],
             "start_time": v["start_time"], "channel": channel, "display": display} for v in vods[:n]]


def youtube_videos(url: str, n: int, display: str | None = None, min_secs: int = 180) -> list[dict]:
    """Newest long videos (or past streams) on a YouTube channel tab. Shorts and live streams are skipped."""
    res = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", str(n * 4),
                          "--no-warnings", url], capture_output=True, text=True)
    if res.returncode != 0:
        print(f"  couldn't list {url}: {res.stderr.strip()[-300:]}")
        return []
    return parse_youtube_listing(json.loads(res.stdout), n, display, min_secs)


def parse_youtube_listing(data: dict, n: int, display: str | None = None, min_secs: int = 180) -> list[dict]:
    channel = (data.get("uploader_id") or data.get("channel") or "youtube").lstrip("@")
    out = []
    for e in data.get("entries") or []:
        if e.get("live_status") in ("is_live", "is_upcoming") or (e.get("duration") or 0) < min_secs:
            continue
        out.append({"id": e["id"], "platform": "youtube", "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "title": e.get("title") or "", "duration": e.get("duration") or 0,
                    "channel": channel, "display": display})
    return out[:n]


def discover_sources(args, work: Path, history: set, campaign: dict) -> None:
    """Campaign `sources`: [{"type": "youtube", "url": ...} | {"type": "kick", "channel": ...}, ...]."""
    vods = []
    for src in campaign["sources"]:
        per = src.get("vods", args.vods)
        if src["type"] == "kick":
            try:
                vods += kick_vods(src["channel"], per, campaign.get("streamer"), src.get("category"))
            except Exception as e:
                print(f"  kick.com/{src['channel']} failed: {e}")
        elif src["type"] == "youtube":
            found = youtube_videos(src["url"], per, campaign.get("streamer"), src.get("min_secs", 180))
            print(f"{src['url']}: {len(found)} videos")
            vods += found
    write_candidates(work, score_vods(args, work, history, vods), args.n)


def library_candidates(campaign: dict, history: set, n: int) -> list[dict]:
    """Whole approved source videos (Drive files, YouTube links), least recently used first.

    Each run prepares `n` sources; picks then cut one or more segments from them.
    A source is used again only after every other source has had a turn.
    """
    lib = campaign["library"]
    used = [s for s in history if s.startswith("lib-")]
    fresh = [x for x in lib if f"lib-{x['id']}" not in used]
    order = fresh + [x for x in lib if x not in fresh]
    out = []
    for x in order[:n]:
        url = x.get("url") or f"https://drive.google.com/file/d/{x['id']}/view"
        out.append({"slug": f"lib-{x['id']}", "platform": x["type"], "id": x["id"], "url": url,
                    "title": x.get("title", x["id"]), "broadcaster": {"login": re.sub(r"\W+", "", x.get("creator", "source")).lower() or "source",
                                                                      "displayName": x.get("creator", "Source")},
                    "viewCount": x.get("views", 0), "velocity": 0, "ageHours": None, "kind": x.get("kind", "")})
    return out


def download_drive(file_id: str, dest: Path) -> Path:
    """Public ('anyone with the link') Google Drive file via gdown."""
    import gdown

    out = gdown.download(id=file_id, output=str(dest), quiet=True)
    if not out:
        raise RuntimeError(f"Drive download failed for {file_id} (is it shared publicly?)")
    return Path(out)


def discover_kick(args, work: Path, history: set) -> None:
    """Score the channel's newest Kick GTA VODs and keep the top unused moments as candidates."""
    vods = kick_vods(args.kick_channel, args.vods, args.streamer, "grand theft auto")
    write_candidates(work, score_vods(args, work, history, vods), args.n)


VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def local_candidates(source_dir: Path, history: set, n: int, label: str) -> list[dict]:
    """Campaign resource clips (e.g. the brand's own AI character footage) as candidates."""
    import caption_clip as cc

    out = []
    for f in sorted(source_dir.iterdir()) if source_dir.is_dir() else []:
        slug = "local-" + re.sub(r"[^a-z0-9]+", "-", f.stem.lower()).strip("-")
        if f.suffix.lower() not in VIDEO_EXTS or slug in history:
            continue
        try:
            dur = cc.probe(f)[2]
        except Exception:
            continue
        out.append({"slug": slug, "platform": "local", "path": str(f.resolve()), "url": "", "title": f.stem,
                    "broadcaster": {"login": "resource", "displayName": label}, "viewCount": 0,
                    "velocity": 0, "ageHours": None, "durationSeconds": round(dur)})
    return out[:n]


def discover(args) -> None:
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    history = set()
    if args.history and Path(args.history).exists():
        history = set(json.loads(Path(args.history).read_text()))
    campaign = load_campaign(args.campaign)
    if campaign.get("kick_channel") and not args.kick_channel and not args.channels:
        args.kick_channel = campaign["kick_channel"]
        args.streamer = args.streamer or campaign.get("streamer")
    if campaign.get("discover"):
        for k, v in campaign["discover"].items():
            setattr(args, k, v)
    if campaign.get("library") and not args.channels:
        picked = library_candidates(campaign, history, args.n)
        (work / "candidates.json").write_text(json.dumps(picked, indent=1, ensure_ascii=False))
        print(f"{len(picked)} source videos -> {work / 'candidates.json'}")
        for c in picked:
            print(f"  {c['slug']}  {c['broadcaster']['displayName']}: {c['title']}")
        return
    if campaign.get("sources") and not args.channels:
        return discover_sources(args, work, history, campaign)
    if args.kick_channel:
        return discover_kick(args, work, history)
    keywords = [k.lower() for k in (args.keywords.split(",") if args.keywords else campaign.get("title_keywords", []))]
    local = []
    if campaign.get("source_dir") and args.local:
        local = local_candidates(ROOT / campaign["source_dir"], history, args.local,
                                 campaign.get("source_label", "Campaign resource"))
        print(f"{len(local)} unused resource clips in {campaign['source_dir']}")

    if args.channels:
        # Watchlist mode: each channel's top clips, kept only if they are of this game.
        edges = []
        for login in read_channels(args.channels):
            try:
                data = gql_query(CHANNEL_CLIPS_QUERY, {"login": login, "period": args.period})
            except RuntimeError as e:
                print(f"  {login}: skipped ({e})")
                continue
            for e in (((data.get("user") or {}).get("clips") or {}).get("edges") or []):
                if ((e["node"].get("game") or {}).get("name") or "") == args.game:
                    edges.append(e)
        print(f"{len(edges)} {args.game} clips from {len(read_channels(args.channels))} channels")
    else:
        data = gql_query(CLIPS_QUERY, {"game": args.game, "first": 100, "period": args.period})
        edges = ((data.get("game") or {}).get("clips") or {}).get("edges") or []
    now = dt.datetime.now(dt.timezone.utc)
    langs = {l.strip().upper() for l in args.languages.split(",")}
    out, per_streamer = [], {}
    for e in edges:
        c = e["node"]
        if c["slug"] in history or (c.get("language") or "").upper() not in langs:
            continue
        if not args.min_secs <= (c.get("durationSeconds") or 0) <= args.max_secs:
            continue
        created = dt.datetime.fromisoformat(c["createdAt"].replace("Z", "+00:00"))
        hours = max(0.5, (now - created).total_seconds() / 3600)
        # Views per hour, softened so a very fresh clip with few views doesn't win.
        c["velocity"] = round(c["viewCount"] / hours ** 0.8, 1)
        c["ageHours"] = round(hours, 1)
        out.append(c)
    out.sort(key=lambda c: c["velocity"], reverse=True)
    if keywords:
        # Clips whose title names what the campaign is about come first.
        for c in out:
            c["keywordMatch"] = any(k in (c.get("title") or "").lower() for k in keywords)
        out.sort(key=lambda c: not c["keywordMatch"])
        print(f"{sum(c['keywordMatch'] for c in out)} clips mention {', '.join(keywords)} in the title")
    picked = []
    for c in out:
        login = c["broadcaster"]["login"]
        if per_streamer.get(login, 0) >= args.per_streamer:
            continue
        per_streamer[login] = per_streamer.get(login, 0) + 1
        picked.append(c)
        if len(picked) >= args.n:
            break
    picked += local
    (work / "candidates.json").write_text(json.dumps(picked, indent=1, ensure_ascii=False))
    print(f"{len(picked)} candidates -> {work / 'candidates.json'}")
    for c in picked:
        print(f"  {c['viewCount']:>7} views  {c['velocity']:>7}/h^0.8  {c['durationSeconds']:>3}s  "
              f"{c['broadcaster']['login']:<16} {c['slug']}  | {c['title'][:50]}")


# --------------------------------------------------------------------------- #
# prepare
# --------------------------------------------------------------------------- #
def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {res.stderr.strip()[:400]}")


def timed_transcript(words: list[dict], every: float = 10.0) -> str:
    """Transcript with a [m:ss] stamp every ~10 s, for choosing segments in a long source."""
    lines, cur, mark = [], [], None
    for w in words:
        if mark is None:
            mark = w["start"]
        cur.append(w["word"].strip())
        if w["end"] - mark >= every:
            lines.append(f"[{int(mark // 60)}:{int(mark % 60):02d}] {' '.join(cur)}")
            cur, mark = [], None
    if cur:
        lines.append(f"[{int(mark // 60)}:{int(mark % 60):02d}] {' '.join(cur)}")
    return "\n".join(lines)


def reject_reason(campaign: dict, text: str) -> str | None:
    """Campaign `reject_regex` (e.g. talent the brand no longer allows) found in title or speech."""
    rx = campaign.get("reject_regex")
    m = re.search(rx, text, re.I) if rx else None
    return f"mentions {m.group(0)!r}: campaign says reject" if m else None


def prepare(args) -> None:
    import caption_clip as cc
    import facecam

    work = Path(args.work)
    cands = json.loads((work / "candidates.json").read_text())
    campaign = load_campaign(args.campaign)
    translate = args.translate or campaign.get("translate", False)
    model = args.model[:-3] if translate and args.model.endswith(".en") else args.model
    sources: dict[str, dict] = {}
    review = []
    for c in cands:
        d = work / c["slug"]
        d.mkdir(exist_ok=True)
        clip = d / "clip.mp4"
        try:
            if not clip.exists() and c.get("platform") == "gdrive":
                print(f"[{c['slug']}] downloading from Google Drive")
                src = download_drive(c["id"], d / "source.mp4")
                run([ca.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-vf",
                     "scale=-2:'min(1080,ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                     "-c:a", "aac", "-b:a", "192k", str(clip)])
                src.unlink()
            elif not clip.exists() and c.get("platform") == "youtube_video":
                print(f"[{c['slug']}] downloading from YouTube")
                run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-f",
                     "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4",
                     "-o", str(clip), c["url"]])
            elif not clip.exists() and c.get("platform") in ("kick", "youtube"):
                print(f"[{c['slug']}] cutting {c['timestamp']} from the VOD")
                if c["url"] not in sources:
                    sources[c["url"]] = ca.resolve_vod(c["url"], "1080p")
                info = sources[c["url"]]
                ca.cut_clip(info["video_url"], c["start"], c["end"], clip, info["http_headers"], copy=False)
            elif not clip.exists() and c.get("platform") == "local":
                print(f"[{c['slug']}] copying resource clip")
                run([ca.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", "-i", c["path"],
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-c:a", "aac", str(clip)])
            elif not clip.exists():
                print(f"[{c['slug']}] downloading")
                src = cc.download_clip(c["url"], d / "dl")
                src.rename(clip)
            print(f"[{c['slug']}] {'translating' if translate else 'transcribing'}")
            words_path = d / "words.json"
            lang_path = d / "language.txt"
            if not words_path.exists():
                info_out: dict = {}
                words_path.write_text(json.dumps(
                    cc.transcribe(clip, model, task="translate" if translate else "transcribe", info_out=info_out),
                    indent=1, ensure_ascii=False))
                lang_path.write_text(info_out.get("language") or "")
            words = cc.fix_words(json.loads(words_path.read_text()), campaign.get("word_fixes", []))
            words_path.write_text(json.dumps(words, indent=1, ensure_ascii=False))
            box = facecam.detect(str(clip))
            fx = facecam.face_x(str(clip)) if campaign.get("layout") == "face" and not box else None
            dur = cc.probe(clip)[2]
            if dur > 90:
                # Long source: a timestamped frame every few seconds (max 60) to choose segments by eye.
                step = max(5, math.ceil(dur / 60))
                n = math.ceil(dur / step)
                run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(clip), "-vf",
                     f"fps=1/{step},scale=320:-2,drawtext=text='%{{pts\\:hms}}':x=6:y=6:fontsize=22:"
                     f"fontcolor=yellow:box=1:boxcolor=black@0.6,setpts=PTS*{step},"
                     f"tile=6x{math.ceil(n / 6)}", "-frames:v", "1", str(d / "sheet.jpg")])
            else:
                # One frame per second for content review.
                cols = 6
                rows = max(1, math.ceil(dur / cols))
                run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(clip), "-vf",
                     f"fps=1,scale=320:-2,tile={cols}x{rows}", "-frames:v", "1", str(d / "sheet.jpg")])
            # A full frame with a grid every 120 source px, for measuring a facecam by eye.
            run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{min(dur / 2, 5):.1f}",
                 "-i", str(clip), "-vf", "scale=1920:1080,drawgrid=w=120:h=120:t=2:c=yellow@0.7,scale=960:-2",
                 "-frames:v", "1", str(d / "grid.jpg")])
            # One frame of the vertical layout, to check the facecam crop.
            layout, _ = cc.vertical_layout(box, fill="blur")
            run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{min(dur / 2, 5):.1f}",
                 "-i", str(clip), "-filter_complex", layout.replace("[stack]", ",scale=540:-2[o]"),
                 "-map", "[o]", "-frames:v", "1", str(d / "layout.jpg")])
            review.append({
                "slug": c["slug"], "streamer": c["broadcaster"]["displayName"], "title": c["title"],
                "views": c["viewCount"], "ageHours": c["ageHours"], "seconds": round(dur, 1),
                "url": c["url"] + (f"  (at {c['timestamp']})" if c.get("timestamp") else ""),
                "spoken_language": lang_path.read_text() if lang_path.exists() else "en",
                "chat_words": c.get("top_words"),
                "facecam": list(box) if box else None, "face_x": fx,
                "transcript": " ".join(w["word"] for w in words),
                "transcript_timed": timed_transcript(words) if dur > 90 else None,
                "warning": reject_reason(campaign, c["title"] + " " + " ".join(w["word"] for w in words)),
                "sheet": str(d / "sheet.jpg"), "layout": str(d / "layout.jpg"), "grid": str(d / "grid.jpg"),
                "words": str(words_path),
            })
        except Exception as e:  # one bad clip must not stop the run
            print(f"[{c['slug']}] skipped: {e}")
    (work / "review.json").write_text(json.dumps(review, indent=1, ensure_ascii=False))
    print(f"{len(review)} prepared -> {work / 'review.json'}")


# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def fit_size(src: Path, dest: Path, limit: int) -> None:
    """Copy, or re-encode with 2-pass x264 so the file fits under `limit` bytes."""
    if src.stat().st_size <= limit:
        dest.write_bytes(src.read_bytes())
        return
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(src)], capture_output=True, text=True).stdout)
    vbit = int((limit * 0.95 * 8 / dur - 128_000) / 1000)
    log = dest.with_suffix(".passlog")
    run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-c:v", "libx264",
         "-preset", "slow", "-b:v", f"{vbit}k", "-pass", "1", "-passlogfile", str(log), "-an", "-f", "null", "-"])
    run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-c:v", "libx264",
         "-preset", "slow", "-b:v", f"{vbit}k", "-pass", "2", "-passlogfile", str(log),
         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(dest)])
    for f in dest.parent.glob(log.name + "*"):
        f.unlink()


def post_caption(text: str, campaign: dict) -> str:
    """Append the campaign's required tag and hashtags if the caption lacks them."""
    extra = [t for t in [campaign.get("tag"), *campaign.get("required_hashtags", [])]
             if t and t.lower() not in text.lower()]
    return " ".join([text.strip(), *extra]).strip()


def pick_comment(campaign: dict, i: int) -> str:
    """The comment to post (and pin) from your own account, rotated across the day's clips."""
    options = campaign.get("comments") or []
    return options[(i - 1) % len(options)] if options else ""


def fit_length(p: dict, clip: Path, max_seconds: float) -> None:
    """Trim the pick's end so clip + teaser stays within the campaign's maximum length."""
    import caption_clip as cc

    teaser = (p["teaser"][1] - p["teaser"][0]) if p.get("teaser") else 0.0
    start = p.get("start") or 0.0
    end = p.get("end") if p.get("end") is not None else cc.probe(clip)[2]
    if end - start + teaser > max_seconds:
        p["end"] = round(start + max_seconds - teaser - 0.1, 2)
        print(f"[{p['slug']}] trimmed to {p['end'] - start + teaser:.1f}s to fit {max_seconds:g}s")


def review_by_slug(work: Path) -> dict:
    path = work / "review.json"
    return {r["slug"]: r for r in json.loads(path.read_text())} if path.exists() else {}


def render(args) -> None:
    import facecam

    import caption_clip as cc

    work = Path(args.work)
    campaign = load_campaign(args.campaign)
    picks = json.loads(Path(args.picks).read_text())
    cands = {c["slug"]: c for c in json.loads((work / "candidates.json").read_text())}
    final = work / "final"
    final.mkdir(exist_ok=True)
    manifest = []
    failed = []
    for i, p in enumerate(picks, 1):
        try:
            manifest.append(render_one(i, p, work, cands, campaign, final))
        except (Exception, SystemExit) as e:   # one bad pick must not stop the others
            print(f"[{p.get('slug')}] NOT rendered: {e}")
            failed.append({"slug": p.get("slug"), "error": str(e)})
    (final / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    if failed:
        (final / "failed.json").write_text(json.dumps(failed, indent=1, ensure_ascii=False))
    print(f"{len(manifest)} rendered -> {final / 'manifest.json'}" + (f", {len(failed)} failed" if failed else ""))


def combine_segments(i: int, p: dict, work: Path) -> Path:
    """Join several (slug, start, end) pieces, e.g. a talking moment then b-roll of the
    whole home, into one clip with matching word timings. Returns its folder."""
    import caption_clip as cc

    d = work / "_combo" / str(i)
    d.mkdir(parents=True, exist_ok=True)
    pieces, words, offset = [], [], 0.0
    for k, seg in enumerate(p["segments"]):
        src = work / seg["slug"]
        piece = d / f"part{k}.mp4"
        run([ca.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", "-ss", str(seg["start"]),
             "-to", str(seg["end"]), "-i", str(src / "clip.mp4"), "-vf", "scale=1920:1080,setsar=1,fps=30",
             "-af", "aresample=48000", "-ac", "2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
             "-c:a", "aac", "-b:a", "192k", str(piece)])
        seg_words = [] if seg.get("mute") else json.loads((src / "words.json").read_text())
        seg_words = cc.shift_words(seg_words, -seg["start"], seg["start"], seg["end"])
        if p.get("jump_cuts") and seg_words and not seg.get("teaser"):
            # Only speech gets tightened; silent b-roll of the home stays whole.
            piece, seg_words, _ = cc.apply_jump_cuts(piece, seg_words, d / f"part{k}_cut.mp4", p.get("jump_gap", 0.6))
        words += cc.shift_words(seg_words, offset)
        offset += cc.probe(piece)[2]
        pieces.append(piece)
    n = len(pieces)
    inputs = [x for pc in pieces for x in ("-i", str(pc))]
    run([ca.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-y", *inputs, "-filter_complex",
         "".join(f"[{k}:v][{k}:a]" for k in range(n)) + f"concat=n={n}:v=1:a=1[v][a]",
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
         "-c:a", "aac", "-b:a", "192k", str(d / "clip.mp4")])
    (d / "words.json").write_text(json.dumps(words, indent=1, ensure_ascii=False))
    return d


def render_one(i: int, p: dict, work: Path, cands: dict, campaign: dict, final: Path) -> dict:
    import caption_clip as cc
    import facecam

    if p.get("segments"):
        segs = list(p["segments"])
        if isinstance(p.get("teaser"), dict):
            # Cold open given in source time: {"slug", "start", "end"}, played first.
            segs = [{**p["teaser"], "teaser": True}] + segs
        p = {**p, "segments": segs, "slug": segs[-1 if segs[0].get("teaser") and len(segs) > 1 else 0]["slug"],
             "start": None, "end": None, "teaser": None,
             "jump_gap": campaign.get("jump_gap", 0.6)}
        p["slug"] = next(s["slug"] for s in segs if not s.get("teaser"))
        d = combine_segments(i, p, work)
    else:
        d = work / p["slug"]
    c = cands[p["slug"]]
    caption_text = p.get("post_caption", "")
    rx = campaign.get("forbid_regex")
    if rx and (m := re.search(rx, f"{p['hook']} {p.get('context', '')} {caption_text}", re.I)):
        raise SystemExit(f"forbidden text {m.group(0)!r} in hook/caption")
    if campaign.get("caption_must_match") and not re.search(campaign["caption_must_match"], caption_text, re.I):
        raise SystemExit(f"post_caption must mention the brand/product ({campaign['caption_must_match']})")
    name = f"{i}_{c['broadcaster']['login']}"
    argv = ["--video", str(d / "clip.mp4"), "--words", str(d / "words.json"), "--vertical",
            "--censor", "--output", str(d / "out"), "--name", name, "--hook", p["hook"], "--max-words", "3"]
    if campaign.get("require_hook_regex"):
        argv += ["--require-text", campaign["require_hook_regex"]]
    if campaign.get("min_seconds") and not campaign.get("brand_safe"):
        argv += ["--min-seconds", str(campaign["min_seconds"])]
    if campaign.get("max_seconds") and not campaign.get("brand_safe"):
        argv += ["--max-seconds", str(campaign["max_seconds"])]
        fit_length(p, d / "clip.mp4", campaign["max_seconds"])
    if campaign.get("end_card"):
        card = ROOT / campaign["end_card"]
        if not card.exists():
            raise SystemExit(f"End card missing: put the campaign's end card clip at {card}")
        argv += ["--end-card", str(card), "--end-card-seconds", str(campaign.get("end_card_seconds", 3)),
                 "--end-card-y", str(p.get("end_card_y", campaign.get("end_card_y", 0.5)))]
    context = p.get("context") or (campaign.get("resource_context") if c.get("platform") == "local" else None)
    if context and not campaign.get("brand_safe"):
        argv += ["--context", context]
    if p.get("teaser") and not campaign.get("brand_safe"):
        argv += ["--teaser", ",".join(str(v) for v in p["teaser"])]
    if campaign.get("word_fixes"):
        argv += ["--word-fixes", campaign["_path"]]
    if campaign.get("forbid_regex"):
        argv += ["--forbid-text", campaign["forbid_regex"]]
    if campaign.get("misspell_regex"):
        argv += ["--forbid-words", campaign["misspell_regex"]]
    if p.get("jump_cuts") and not p.get("segments"):
        argv += ["--jump-cuts", str(campaign.get("jump_gap", 0.6))]
    if campaign.get("brand_safe"):
        # Sponsor branding must stay visible: whole frame, no crop, no cover, no added logo.
        argv += ["--brand-safe", "--min-seconds", str(campaign.get("min_seconds", 10))]
        if p.get("context"):
            argv += ["--context", p["context"]]
        if p.get("teaser"):
            argv += ["--teaser", ",".join(str(v) for v in p["teaser"])]
    elif campaign.get("logo", str(LOGO)):
        argv += ["--logo", str(ROOT / campaign.get("logo", "assets/logo.webp")), "--logo-position", "top-right"]
    if campaign.get("layout") == "choose" and p.get("layout", "full") == "full":
        argv += ["--fill", "blur"]   # whole 16:9 frame: shows the entire home
    elif campaign.get("layout") in ("face", "choose"):
        # Talking head: a vertical crop centred on the speaker (or facecam-over-content for streams).
        fx = p.get("face_x", rv.get("face_x") if (rv := review_by_slug(work).get(p["slug"])) else None)
        if p.get("facecam"):
            argv += ["--facecam", ",".join(str(int(v)) for v in p["facecam"])]
        else:
            argv += ["--game-x", str(facecam.crop_x_for_face(fx) if fx is not None else 0.5)]
            argv += ["--caption-y", str(campaign.get("caption_y", 0.78))]
    elif p.get("facecam") and not campaign.get("brand_safe"):
        argv += ["--facecam", ",".join(str(int(v)) for v in p["facecam"])]
    elif not campaign.get("brand_safe"):
        argv += ["--fill", "blur"]
    if p.get("cover") and not campaign.get("brand_safe"):
        argv += ["--cover", ",".join(str(int(v)) for v in p["cover"])]
    if p.get("start") is not None:
        argv += ["--start", str(p["start"])]
    if p.get("end") is not None:
        argv += ["--end", str(p["end"])]
    print(f"[{p['slug']}] rendering {name}")
    rc = cc.main(argv)
    if rc:
        raise RuntimeError(f"caption_clip exited with {rc}")
    out = d / "out" / f"{name}_captioned.mp4"
    dest = final / f"{name}.mp4"
    fit_size(out, dest, MAX_UPLOAD_BYTES)
    entry = {
        "n": i, "file": dest.name, "path": str(dest), "bytes": dest.stat().st_size,
        "slug": p["slug"], "streamer": c["broadcaster"]["displayName"], "title": p["hook"],
        "post_caption": post_caption(caption_text, campaign), "source_url": c["url"],
        "pin_comment": p.get("pin_comment") or pick_comment(campaign, i),
        "views": c["viewCount"], "seconds": round(cc.probe(dest)[2]),
    }
    if campaign.get("x_url"):
        entry["x_caption"] = f"{caption_text} {campaign['x_url']}".strip()
    return entry


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover")
    d.add_argument("--work", required=True)
    d.add_argument("--history", help="JSON list of clip slugs already used")
    d.add_argument("--game", default="Grand Theft Auto VI")
    d.add_argument("--channels", help="Only these channels: comma-separated logins or a file "
                                      "(e.g. watchlists/celebrities.txt)")
    d.add_argument("--period", default="LAST_DAY", choices=["LAST_DAY", "LAST_WEEK", "LAST_MONTH", "ALL_TIME"])
    d.add_argument("--languages", default="EN")
    d.add_argument("--n", type=int, default=8, help="Candidates to prepare (default 8)")
    d.add_argument("--per-streamer", type=int, default=2)
    d.add_argument("--min-secs", type=int, default=10)
    d.add_argument("--max-secs", type=int, default=60)
    d.add_argument("--campaign", help="Campaign profile, e.g. campaigns/fanvue_ai_lucia.json")
    d.add_argument("--keywords", help="Comma-separated title words to rank first (default: the campaign's title_keywords)")
    d.add_argument("--local", type=int, default=2, help="Resource clips to add from the campaign's source_dir (default 2)")
    d.add_argument("--kick-channel", help="Score this Kick channel's newest VODs instead of Twitch clips")
    d.add_argument("--streamer", help="Display name for --kick-channel")
    d.add_argument("--vods", type=int, default=1, help="Kick: how many of the newest VODs to score (default 1)")
    d.add_argument("--clip-length", type=float, default=40, help="Kick: candidate clip length in seconds (default 40)")
    d.add_argument("--style", default="hype", choices=sorted(ca.STYLES), help="Kick: scoring style (default hype)")
    pr = sub.add_parser("prepare")
    pr.add_argument("--work", required=True)
    pr.add_argument("--model", default="medium.en")
    pr.add_argument("--campaign", help="Campaign profile")
    pr.add_argument("--translate", action="store_true", help="English subtitles from any spoken language")
    r = sub.add_parser("render")
    r.add_argument("--work", required=True)
    r.add_argument("--picks", required=True)
    r.add_argument("--campaign", help="Campaign profile (branding rules, required tags)")
    args = p.parse_args(argv)
    ca.logging.basicConfig(level=ca.logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                           datefmt="%H:%M:%S")
    {"discover": discover, "prepare": prepare, "render": render}[args.cmd](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
