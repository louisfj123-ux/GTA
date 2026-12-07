"""kick.py - Kick.com VODs and chat replay for the clip agent.

Kick sits behind Cloudflare, which blocks plain HTTP clients. When curl_cffi is
installed (pip install curl_cffi) requests impersonate Chrome; otherwise a
browser User-Agent is sent with urllib, which often works but may get 403s.
yt-dlp's Kick extractor needs curl_cffi for the same reason.

The API is unofficial and can change. Everything here fails soft: callers fall
back to audio-only scoring when chat can't be fetched.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("clip_agent")

API = "https://kick.com/api"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def is_kick(url: str | None) -> bool:
    return bool(url) and "kick.com/" in url


def parse_video_id(url: str) -> str:
    m = UUID_RE.search(url)
    if not m:
        raise SystemExit(f"Could not find a Kick video id in {url!r}")
    return m.group(0).lower()


def get_json(url: str, retries: int = 3):
    last = None
    for i in range(retries):
        try:
            try:
                from curl_cffi import requests as creq
                r = creq.get(url, impersonate="chrome", timeout=30)
                if r.status_code == 200:
                    return r.json()
                last = RuntimeError(f"HTTP {r.status_code} from {url}")
            except ImportError:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # network errors, Cloudflare blocks
            last = e
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"Kick API request failed: {last}")


def _parse_time(s: str) -> dt.datetime:
    s = s.replace("T", " ").replace("Z", "").split(".")[0].split("+")[0]
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)


def latest_vods(channel: str, n: int = 3) -> list[dict]:
    """Newest finished VODs of a channel, newest first."""
    data = get_json(f"{API}/v2/channels/{channel}/videos")
    items = data if isinstance(data, list) else data.get("data") or data.get("videos") or []
    out = []
    for it in items:
        video = it.get("video") or {}
        uuid = video.get("uuid") or it.get("uuid")
        if not uuid or it.get("is_live"):
            continue
        out.append({
            "uuid": uuid,
            "url": f"https://kick.com/{channel}/videos/{uuid}",
            "title": it.get("session_title") or "",
            "duration": (it.get("duration") or 0) / 1000,   # Kick reports milliseconds
            "start_time": it.get("start_time") or it.get("created_at") or "",
            "categories": [c.get("name") for c in it.get("categories") or [] if c.get("name")],
        })
    out.sort(key=lambda v: v["start_time"], reverse=True)
    _use_playback_ids(channel, out)
    return out[:n]


def _use_playback_ids(channel: str, vods: list[dict]) -> None:
    """Point each VOD's url at the id Kick's playback API (and yt-dlp) now expect.

    The v2 list still reports the old v4 uuids, which the playback API answers
    with NOT_FOUND. yt-dlp's channel listing has the new ids; match on title and
    duration. `uuid` keeps the old id for the chat replay endpoints.
    """
    import subprocess
    import sys
    res = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--no-warnings",
                          "--playlist-end", str(len(vods) + 5), f"https://kick.com/{channel}/videos"],
                         capture_output=True, text=True)
    if res.returncode != 0:
        log.warning("couldn't list kick.com/%s with yt-dlp; keeping old video ids", channel)
        return
    entries = json.loads(res.stdout).get("entries") or []
    for v in vods:
        for e in entries:
            if e.get("title") == v["title"] and abs((e.get("duration") or 0) - v["duration"]) < 5:
                v["url"] = f"https://kick.com/{channel}/videos/{e['id']}"
                break


def video_info(uuid: str) -> dict:
    """channel id and stream start time, needed for the chat replay."""
    data = get_json(f"{API}/v1/video/{uuid}")
    ls = data.get("livestream") or {}
    channel = ls.get("channel") or {}
    return {
        "channel_id": ls.get("channel_id") or channel.get("id"),
        "channel": channel.get("slug") or "",
        "start": _parse_time(ls.get("start_time") or ls.get("created_at")),
        "duration": (ls.get("duration") or 0) / 1000,
        "title": ls.get("session_title") or "",
    }


def _chat_segment(channel_id, start: dt.datetime, seg_start: float, seg_end: float) -> list[tuple[float, str]]:
    """Messages between seg_start and seg_end seconds into the stream.

    The replay endpoint returns a few seconds of messages after `start_time`;
    walk forward using the last message's timestamp (or a 5 s step when empty).
    """
    out, t = [], seg_start
    while t < seg_end:
        stamp = (start + dt.timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        data = get_json(f"{API}/v2/channels/{channel_id}/messages?start_time={stamp}")
        msgs = ((data.get("data") or {}).get("messages")) or []
        latest = t
        for m in msgs:
            at = (_parse_time(m["created_at"]) - start).total_seconds()
            if seg_start <= at < seg_end and at >= t:
                out.append((at, m.get("content") or ""))
            latest = max(latest, at)
        t = latest + 1 if latest > t else t + 5
    return out


def fetch_chat(uuid: str, duration: float, workers: int = 12, segment: int = 600,
               time_budget: float = 600) -> list[tuple[float, str]]:
    """(seconds_into_stream, text) for the whole VOD, fetched in parallel segments."""
    info = video_info(uuid)
    duration = duration or info["duration"]
    if not info["channel_id"] or not duration:
        raise RuntimeError("Kick video metadata is missing the channel id or duration")
    began = time.monotonic()
    bounds = [(s, min(duration, s + segment)) for s in range(0, int(duration) + 1, segment)]
    msgs: dict[tuple[float, str], None] = {}
    with ThreadPoolExecutor(workers) as ex:
        futures = [ex.submit(_chat_segment, info["channel_id"], info["start"], a, b) for a, b in bounds]
        for f in futures:
            remaining = time_budget - (time.monotonic() - began)
            for m in f.result(timeout=max(1, remaining)):
                msgs[m] = None
    return sorted(msgs)
