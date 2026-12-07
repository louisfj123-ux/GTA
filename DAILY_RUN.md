# Daily TikTok run

The steps a scheduled Claude session follows each morning to turn the day's
best GTA 6 moments into 3 ready-to-post TikToks on the delivery page.

- Delivery page: https://claude.ai/artifact/DKw2g9riKUkdLTCGWKW9zA
- Work folder: `work/<date>` inside the repo checkout (it is git-ignored).
- Tools: `daily_hunt.py` (discover, prepare, render), `daily_page.py` (page state and build).
- Set `HF_HUB_DISABLE_XET=1` for every command; the speech model downloads on first use.

## Current campaign: Fanvue AI Lucia / creatorinseconds.com (from 2026-12-07)

Profile: `campaigns/fanvue_ai_lucia.json`. **This section overrides steps 2–4 below.**
Previous campaigns (ClipUp logo, Gattouz × 1WIN) have ended: no ClipUp logo, no Kick.
The point of every video is to get people to try creatorinseconds.com (Fanvue's AI character builder).

**Before the first run** the repo needs `assets/creatorinseconds_endcard.mp4` (the campaign's end card).
Render stops with a clear message if it's missing. AI Lucia resource clips in `resources/ai_lucia/` are optional.

**2. Find and prepare.** GTA VI Twitch clips with Lucia in the title come first, plus up to 2 unused resource clips:

```bash
python daily_hunt.py discover --work work/<date> --history work/<date>/history.json --n 8 --campaign campaigns/fanvue_ai_lucia.json
python daily_hunt.py prepare  --work work/<date> --campaign campaigns/fanvue_ai_lucia.json
```

**3. Review.** Use the criteria in step 3 below. Prefer clips where Lucia is clearly on screen, since the video has to make sense
next to a line about making your own AI Lucia. Also reject a clip when:
- Lucia isn't in it (check `sheet.jpg`), unless it's a resource clip
- it is sexual or suggestive in any way, including the resource clips (the audience includes teenagers)
- it's blurry or low quality (the campaign rejects low-effort clips)

Each pick in `picks.json`:

```json
{"slug": "...", "hook": "You can make your own AI Lucia in seconds",
 "context": "Lucia in GTA 6 vs the AI version", "teaser": [6.0, 8.0], "start": 2.0, "end": 16.0,
 "end_card_y": 0.5, "post_caption": "GTA 6 Lucia vs AI Lucia, which one wins? 👀"}
```

- `hook` (**required, must mention AI**: render refuses it otherwise; no AI line = not paid). It's shown for the whole video.
  Rotate lines like: "You can make your own AI Lucia in seconds", "GTA 6 Lucia vs AI Lucia, which one wins?",
  "Make your own AI girl like Lucia in seconds", "Made an AI Lucia in 10 seconds". Don't invent earnings
  or promise money ("I made 13k", "get rich with AI"): those are false claims.
- Length must end up 8–20 s including the teaser. Render trims `end` automatically to fit 20 s.
  The end card covers the last 3 s, so pick `end` so the payoff lands before it.
- `end_card_y` (0 top – 1 bottom, default 0.5): move the end card off Lucia's face in the last 3 s (look at the frame).
- Resource clips automatically get the line "She's AI, not the real Lucia" (the campaign requires saying she's AI).
- `post_caption`: one line plus a question. Render adds `#gta6 #lucia #ai #ad`.
- `pin_comment` (optional): render picks one of the campaign's comments otherwise; it's shown on the delivery page.

**4. Render.** `python daily_hunt.py render --work work/<date> --picks work/<date>/picks.json --campaign campaigns/fanvue_ai_lucia.json`.
Check a frame mid-video (AI line readable) and one in the last 2 s (end card clear, full size, not over her face).

**6. Report.** Remind the user: post the comment straight away (pin it on Instagram), submit on Content Rewards
**within 30 minutes** of posting, bio mentions creatorinseconds.com (Instagram: the exact UTM link), and turn on
the paid-partnership disclosure.

## Other campaign: TJR (Reach clipping), run on demand

Profile: `campaigns/tjr.json`. Not part of the daily Fanvue run; use it when the user asks for TJR clips.
Source is TJR's own long videos and streams (YouTube @TJRTrades and @TRichesTrades, Kick tjr): the newest
one of each is scored on laughter/volume spikes (and chat, for streams), and 45 s candidates are cut around the peaks.

```bash
python daily_hunt.py discover --work work/tjr-<date> --n 8 --campaign campaigns/tjr.json
python daily_hunt.py prepare  --work work/tjr-<date> --campaign campaigns/tjr.json
# review, write work/tjr-<date>/picks.json, then:
python daily_hunt.py render   --work work/tjr-<date> --picks work/tjr-<date>/picks.json --campaign campaigns/tjr.json
```

If YouTube asks to "confirm you're not a bot", add `--cookies-from-browser` to yt-dlp or upload the video file instead.

**Review.** Keep: funny moments, quotable lines (trading, discipline, money mindset), big reactions. Reject:
anything that makes TJR look bad or is clipped to mock him; moments that need too much context; clips
showing another creator's logo or watermark; non-English talk. Read the transcript: the quote must land
on its own.

Each pick: `{"slug", "hook", "start", "end", "post_caption"}`, optional `"teaser": [s, e]`, `"facecam"` (stream
with a webcam over charts: use the detected box) or `"face_x"` (talking head: centre of his face, 0–1,
auto-detected in prepare). Length 10–59 s. `hook` is a short English line in his own words or a plain
description ("TJR on why most traders lose"). Never invent quotes. `post_caption` gets `#TJR` added.
**No AI voiceovers or AI-generated visuals, ever** (permanent ban). Whisper subtitles of his real speech are fine.

## Other campaign: BOXABL (ClipFarm), its own daily run

Profile: `campaigns/boxabl.json`. It has its own scheduled task and its own delivery page (the URL is in
that task's prompt): use that page wherever steps 1 and 5 say "delivery page", and build it with
`--title "Daily BOXABL clips" --blurb "Boxabl's approved footage, cut, captioned and checked. Post in order; tag @boxabl (on X use the link instead)."`.

Boxabl pays to promote **the home**. Sources are Boxabl's pre-approved videos (`library` in the profile:
the campaign's Drive folder first, YouTube links as back-up). Each run prepares 3 sources it hasn't used
recently; you cut the clips from them.

**2. Find and prepare.**

```bash
python daily_hunt.py discover --work work/<date> --history work/<date>/history.json --n 3 --campaign campaigns/boxabl.json
python daily_hunt.py prepare  --work work/<date> --campaign campaigns/boxabl.json --model small.en
```

Drive files download with `gdown` (they're shared publicly). If one fails, it's skipped; if YouTube asks to
confirm you're not a bot, skip that source. Long sources get `transcript_timed` ([m:ss] lines) and a
`sheet.jpg` with a timestamp on every frame: use both to find segments. Prepare already corrects
"box able"/"Boxable" to BOXABL in `words.json`.

**3. Review and pick.** Make 3 clips, each from a different moment (vary them: don't reuse a moment).
- Every clip must show the **whole Boxabl home** (exterior or the full interior), not just one feature.
  A talking moment (Elon, Post Malone, a creator's reaction) must be followed by footage of the home:
  use `segments` to add it (from the same source or another prepared one).
- Reject: anything with Kanye (prepare flags it in `warning`), anything about stock, shares, investing,
  the ticker or the NYSE listing (render refuses it), anything political or controversial (Joe Rogan /
  Rick Caruso source: home talk only), mocking or negative moments, other brands' watermarks.
- First 2 seconds: the strongest visual (the home unfolding, the celebrity's face, the big reaction).
  Use `teaser` for a cold open.

```json
{"slug": "lib-<id>", "hook": "Elon Musk lives in a BOXABL Casita",
 "segments": [{"slug": "lib-<id>", "start": 12.0, "end": 24.5},
              {"slug": "lib-<id2>", "start": 40.0, "end": 47.0, "mute": true}],
 "teaser": {"slug": "lib-<id2>", "start": 41.0, "end": 42.5},
 "jump_cuts": true, "layout": "full",
 "post_caption": "The Casita ships flat and unfolds in a day 🏠"}
```

- Single-piece picks can use `start`/`end` (and a `teaser` `[s, e]` in clip time) instead of `segments`.
- `hook` must contain **BOXABL** (render refuses it otherwise). Bold, tells the story on mute.
- `jump_cuts: true` tightens pauses in speech (raw rips are rejected); silent b-roll is never cut.
- `layout`: `"full"` (default) keeps the whole 16:9 frame, best for showing the home; `"face"` crops to
  the speaker (uses `face_x` from review) for a talking-head moment.
- `post_caption` must mention the Casita / foldable home / factory / Boxabl. Render adds `@boxabl #boxabl #casita #ad`
  and an X version with the link. Never mention stock or a ticker.
- 10–60 s. Check `final/failed.json` after render: fix and re-render failed picks.

**4. Render.** `python daily_hunt.py render --work work/<date> --picks work/<date>/picks.json --campaign campaigns/boxabl.json`
Look at a frame of each: the home is visible, BOXABL is on screen, subtitles say BOXABL (not "box able").

**6. Report:** clips made (source, hook), what was rejected and why, and remind: tag @boxabl in every caption
(X: the link), submit each post, no boosting.

## 0. Set up (fresh machine)

Scheduled sessions may start without the repository or its tools. Check first:

```bash
[ -f GTA/daily_hunt.py ] || [ -f daily_hunt.py ] || git clone -b claude/clip-agent-vod-processing-ca11gh https://github.com/louisfj123-ux/GTA
cd GTA 2>/dev/null || true
python3 -c "import yt_dlp, faster_whisper, cv2, curl_cffi, gdown" 2>/dev/null || pip install -q -r requirements.txt
fc-list | grep -qi montserrat || (apt-get update -q && apt-get install -y -q fonts-montserrat) >/dev/null 2>&1
```

Run every later command from the repository root.

## 1. Load yesterday's state

1. Read the delivery page with the Artifact tool (`action: "read"`, the URL above).
2. Copy the JSON inside `<script type="application/json" id="state">…</script>`
   into `work/<date>/state.json`. If the tag holds `/*STATE*/`, write `{"days": [], "history": []}`.
3. `python daily_page.py extract --html work/<date>/state.json --out work/<date>/state.json`
   (this also writes `work/<date>/history.json`, the clips already used).

## 2. Find and prepare candidates

```bash
python daily_hunt.py discover --work work/<date> --history work/<date>/history.json --n 8
python daily_hunt.py prepare  --work work/<date>
```

**Celebrity mode** (when the task's prompt asks for it): add
`--channels watchlists/celebrities.txt --period LAST_WEEK` to discover. It looks only at
famous streamers and celebrities with Twitch channels; clips already used are still skipped.
In hooks and post captions, name the celebrity (e.g. "xQc can't believe this", `#xqc`).

If discover finds fewer than 4 candidates, run it again with `--period LAST_WEEK`.
Discover retries Twitch's occasional "service error" by itself; if it still fails, wait a minute and run it again.

## 3. Review (the judgement step)

For every entry in `work/<date>/review.json`, read the transcript and look at
`sheet.jpg` (one frame per second) and `layout.jpg` (the vertical layout).

Reject a clip if any of these is true:
- any nudity, or sexual or strongly suggestive content (a strip club, a sex scene,
  lingering close-ups of bodies). Bikinis and shirtless men are fine.
- it is not gameplay (Just Chatting, a full-screen camera, mostly menus or maps)
- slurs are a big part of the audio (captions are censored, the audio is not)
- the audio is silent or muted, or nothing actually happens
- it is not in English

Choose the 3 best of the rest: a clear funny or dramatic payoff, a visible
reaction, and different streamers where possible. Fewer than 3 is fine if
the rest fail review; never pad with weak clips.

For each pick, write an entry in `work/<date>/picks.json`:

```json
{"slug": "...", "hook": "Who did that?!", "post_caption": "GTA 6 traffic is undefeated 💀 #gta6 #kaicenat",
 "facecam": [1620, 348, 300, 192], "cover": null, "start": null, "end": null}
```

- `hook`: at most 7 words, sparks curiosity, no emoji (the caption font cannot draw them).
- `post_caption`: one short line plus 2–4 hashtags, always `#gta6` and the streamer.
- `facecam`: take it from review.json if `layout.jpg` shows the streamer's camera
  cropped correctly on top. If the crop is wrong, measure the box on `grid.jpg`
  (yellow lines every 120 px in 1920×1080 coordinates), or use `null` for the
  blurred-background layout, which is always safe.
- `cover` (optional, `[x, y, w, h]`): if the stream shows its own live captions
  (usually white or highlighted words at the bottom centre), measure their area on
  `grid.jpg` and set `cover` so they are blanked out. Otherwise the video shows two
  sets of captions. Leave it out when there are none.
- `start`/`end` (seconds): trim dead air, such as a map or menu at the end.

Fix clear transcription mistakes in the clip's `words.json`, such as names
(Jason, Lucia) and slang ("L driver"). If a word is unclear, delete it rather
than guess.

## 4. Render and check

```bash
python daily_hunt.py render --work work/<date> --picks work/<date>/picks.json
```

Look at one frame from the middle of each `work/<date>/final/*.mp4` to confirm
the captions, the logo (top right) and the facecam crop.

## 5. Publish

1. Upload the videos to the delivery page: Artifact publish with `url` (above),
   `asset: true` and `file_paths` set to the files in `work/<date>/final/`.
2. Write `work/<date>/urls.json` mapping each file name to the `/_blob/...` url it got.
3. Build the page:
   `python daily_page.py build --state work/<date>/state.json --manifest work/<date>/final/manifest.json --urls work/<date>/urls.json --date <date> --out work/<date>/page.html`
4. Publish `work/<date>/page.html` to the delivery page URL (Artifact publish with `url`
   and `file_path`). Leave `capabilities` out so the page keeps them.
5. The build prints `delete_asset_ids`: videos from days that dropped off the page.
   Delete each one (Artifact `action: "delete"`, the page URL, `path` = the id).
   If a delete is refused, leave it; it only costs storage.

## 6. Report

Finish with a short summary: the clips posted to the page (streamer, hook,
Twitch views), what was rejected and why, and any step that failed.
If nothing passed review, say so and leave the page unchanged.
