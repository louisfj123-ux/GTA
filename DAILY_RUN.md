# Daily TikTok run

The steps a scheduled Claude session follows each morning to turn the day's
best GTA 6 moments into 3 ready-to-post TikToks on the delivery page.

- Delivery page: https://claude.ai/artifact/DKw2g9riKUkdLTCGWKW9zA
- Work folder: `work/<date>` inside the repo checkout (it is git-ignored).
- Tools: `daily_hunt.py` (discover, prepare, render), `daily_page.py` (page state and build).
- Set `HF_HUB_DISABLE_XET=1` for every command; the speech model downloads on first use.

## Current campaign: GATTOUZ × GTA VI × 1WIN (from 2026-11-29)

Profile: `campaigns/gattouz_1win.json`. **This section overrides steps 2–4 below.**
The previous ClipUp logo campaign has ended: never add `assets/logo.webp` to these clips.

**2. Find and prepare.** Source is Gattouz's own Kick VODs (kick.com/gattouz0), not Twitch clips:

```bash
python daily_hunt.py discover --work work/<date> --history work/<date>/history.json --n 8 --campaign campaigns/gattouz_1win.json
python daily_hunt.py prepare  --work work/<date> --campaign campaigns/gattouz_1win.json --model medium
```

Discover scores the newest finished GTA VI VOD on chat and audio spikes and cuts 40 s
candidates around the peaks. If it finds fewer than 4 unused moments, add `--vods 2`.
Prepare translates speech to English (Gattouz may not speak English), so `transcript`
is already English; `spoken_language` says what he actually spoke.
If Kick refuses requests (HTTP 403), check `pip install curl_cffi` worked, then retry once.
If it still fails, stop and report it; do not fall back to other streamers.

**3. Review.** Use the criteria in step 3 below, except the "not in English" rule (translation covers it). Also reject a clip when:
- it is not Gattouz's GTA VI gameplay
- the stream's 1WIN branding is not visible in `sheet.jpg` (a clip with no branding doesn't qualify, and we must never add it)
- it has no single standout moment (police chase, Lucia interaction, mission gone wrong, funny exchange with chat)
- it is mainly about gambling or betting, or makes money promises

Each pick in `picks.json`:

```json
{"slug": "...", "hook": "Gattouz vs the entire police force",
 "context": "Gattouz's first GTA VI run: 5 stars, no car left",
 "teaser": [24.0, 26.0], "start": 4.0, "end": 38.0,
 "post_caption": "he really thought he could outrun them 💀 #gta6 #gtavi"}
```

- `teaser` `[s, e]` (1.5–2.5 s, seconds after `start` trimming): the payoff, played first as a cold open so the
  strongest moment is in the first two seconds. Then the clip plays from the start for context.
- `context`: one plain line, under 60 characters, so someone who missed the stream understands. Only true
  facts from the transcript or screen: no invented quotes, no exaggerated claims.
- `start`/`end`: keep the finished clip at least 10 s (render fails below 10 s) and ideally under 40 s.
- No `facecam` or `cover`: the campaign is brand-safe, so the whole stream frame stays visible and uncovered.
- `post_caption`: English, one short line. Render adds `@gattouz #gta6 #gattouz #ad` if they are missing.
- Fix mistranslations in `words.json`, especially names (Jason, Lucia, Gattouz). Delete words you can't fix.

**4. Render.** `python daily_hunt.py render --work work/<date> --picks work/<date>/picks.json --campaign campaigns/gattouz_1win.json`.
Check frames at 1 s and in the middle of each video: the 1WIN branding is fully visible and nothing covers it,
the subtitles are readable English, and the hook and context are above the frame.

**6. Report** the VOD timestamp and score instead of Twitch views. Remind the user to tag Gattouz, turn on
the paid-partnership disclosure, keep comments and likes on, and keep each post public for 7+ days.

## 0. Set up (fresh machine)

Scheduled sessions may start without the repository or its tools. Check first:

```bash
[ -f GTA/daily_hunt.py ] || [ -f daily_hunt.py ] || git clone -b claude/clip-agent-vod-processing-ca11gh https://github.com/louisfj123-ux/GTA
cd GTA 2>/dev/null || true
python3 -c "import yt_dlp, faster_whisper, cv2, curl_cffi" 2>/dev/null || pip install -q -r requirements.txt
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
