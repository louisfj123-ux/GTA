import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import caption_clip as cc  # noqa: E402
import daily_hunt as dh  # noqa: E402
import kick  # noqa: E402

UUID = "3f2a9c1e-1b2c-4d5e-8f90-abcdef123456"


@pytest.mark.parametrize("url", [f"https://kick.com/gattouz0/videos/{UUID}", f"https://kick.com/video/{UUID}?t=10"])
def test_kick_video_id(url):
    assert kick.is_kick(url)
    assert kick.parse_video_id(url) == UUID


def test_kick_latest_vods_skips_live_and_sorts(monkeypatch):
    monkeypatch.setattr(kick, "get_json", lambda url: [
        {"is_live": False, "start_time": "2026-11-27 18:00:00", "duration": 7200000, "session_title": "old",
         "video": {"uuid": "a"}, "categories": [{"name": "Grand Theft Auto VI"}]},
        {"is_live": True, "start_time": "2026-11-29 18:00:00", "video": {"uuid": "live"}},
        {"is_live": False, "start_time": "2026-11-28 18:00:00", "duration": 3600000, "session_title": "new",
         "video": {"uuid": "b"}},
    ])
    vods = kick.latest_vods("gattouz0", 5)
    assert [v["uuid"] for v in vods] == ["b", "a"]
    assert vods[1]["duration"] == 7200 and vods[0]["url"] == "https://kick.com/gattouz0/videos/b"


def test_shift_words_trims_and_offsets():
    words = [{"start": 0.5, "end": 0.9, "word": "a"}, {"start": 2.0, "end": 2.4, "word": "b"},
             {"start": 5.0, "end": 5.3, "word": "c"}]
    assert cc.shift_words(words, -1.0, 1.0, 4.0) == [{"start": 1.0, "end": 1.4, "word": "b"}]


def test_post_caption_adds_missing_tags_once():
    camp = {"tag": "@gattouz", "required_hashtags": ["#gta6", "#ad"]}
    assert dh.post_caption("chaos 💀 #GTA6", camp) == "chaos 💀 #GTA6 @gattouz #ad"


def test_brand_safe_refuses_logo():
    with pytest.raises(SystemExit):
        cc.main(["--video", "x.mp4", "--brand-safe", "--logo", "logo.png"])


def test_require_text_rejects_hook_without_ai():
    with pytest.raises(SystemExit):
        cc.main(["--video", "x.mp4", "--hook", "Lucia is wild", "--require-text", r"\bai\b"])


def test_fit_length_trims_to_max(monkeypatch):
    monkeypatch.setattr(cc, "probe", lambda clip: (1920, 1080, 30.0))
    p = {"slug": "s", "start": 2.0, "teaser": [6.0, 8.0]}
    dh.fit_length(p, Path("clip.mp4"), 20)
    assert p["end"] - p["start"] + 2.0 <= 20


def test_pick_comment_rotates():
    camp = {"comments": ["a", "b"]}
    assert [dh.pick_comment(camp, i) for i in (1, 2, 3)] == ["a", "b", "a"]


def test_fanvue_profile_loads_and_needs_ai_hook():
    import re
    camp = dh.load_campaign("campaigns/fanvue_ai_lucia.json")
    assert re.search(camp["require_hook_regex"], "You can make your own AI Lucia", re.I)
    assert not re.search(camp["require_hook_regex"], "Lucia said what", re.I)
    assert camp["min_seconds"] == 8 and camp["max_seconds"] == 20
    assert not any("13k" in c for c in camp["comments"])


def test_parse_youtube_listing_skips_shorts_and_live():
    data = {"uploader_id": "@TJRTrades", "entries": [
        {"id": "aaaaaaaaaaa", "title": "Live trading", "duration": 7200, "live_status": "was_live"},
        {"id": "bbbbbbbbbbb", "title": "short", "duration": 40},
        {"id": "ccccccccccc", "title": "now live", "duration": None, "live_status": "is_live"},
        {"id": "ddddddddddd", "title": "Video", "duration": 900},
    ]}
    vids = dh.parse_youtube_listing(data, 5, "TJR")
    assert [v["id"] for v in vids] == ["aaaaaaaaaaa", "ddddddddddd"]
    assert vids[0]["channel"] == "TJRTrades" and vids[0]["platform"] == "youtube"


def test_parse_youtube_chat():
    import json as j
    import clip_agent as ca
    line = j.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": "61500", "actions": [{"addChatItemAction": {
        "item": {"liveChatTextMessageRenderer": {"message": {"runs": [{"text": "LMAO "}, {"text": "tjr"}]}}}}}]}})
    msgs = ca.parse_youtube_chat([line, "not json"])
    assert len(msgs) == 1 and msgs[0].t == 61.5 and msgs[0].text == "LMAO tjr"


def test_crop_x_for_face():
    import facecam
    assert facecam.crop_x_for_face(0.5) == 0.5
    assert facecam.crop_x_for_face(0.05) == 0.0 and facecam.crop_x_for_face(0.98) == 1.0


def test_tjr_profile():
    camp = dh.load_campaign("campaigns/tjr.json")
    assert camp["logo"] is None and camp["layout"] == "face"
    assert {s["type"] for s in camp["sources"]} == {"youtube", "kick"}
    assert dh.post_caption("discipline > motivation", camp).endswith("#TJR")


def test_fix_words_merges_split_brand_and_keeps_punctuation():
    camp = dh.load_campaign("campaigns/boxabl.json")
    words = [{"start": i, "end": i + 0.5, "word": " " + w} for i, w in enumerate("the box able, Boxable kasita".split())]
    out = cc.fix_words(words, camp["word_fixes"])
    assert [w["word"].strip() for w in out] == ["the", "BOXABL,", "BOXABL", "Casita"]
    assert out[1]["end"] == 2.5


def test_jump_cut_plan_and_remap():
    words = [{"start": 1.0, "end": 1.5, "word": "a"}, {"start": 1.7, "end": 2.0, "word": "b"},
             {"start": 5.0, "end": 5.4, "word": "c"}]
    keep = cc.jump_cut_plan(words, 6.0, max_gap=0.6)
    assert len(keep) == 2 and keep[0][1] < 5.0
    assert cc.remap_time(5.0, keep) < 3.0


def test_library_rotation_prefers_unused():
    camp = {"library": [{"type": "gdrive", "id": "a"}, {"type": "gdrive", "id": "b"}, {"type": "gdrive", "id": "c"}]}
    got = dh.library_candidates(camp, {"lib-a"}, 2)
    assert [c["slug"] for c in got] == ["lib-b", "lib-c"]


def test_boxabl_rules():
    import re
    camp = dh.load_campaign("campaigns/boxabl.json")
    assert re.search(camp["forbid_regex"], "BOXABL stock is about to fly", re.I)
    assert not re.search(camp["forbid_regex"], "this foldable home ships flat", re.I)
    assert re.search(camp["reject_regex"], "Kanye inside the Casita", re.I)
    assert dh.reject_reason(camp, "Elon tours the factory") is None
    assert "@boxabl" in dh.post_caption("the Casita folds out", camp)
