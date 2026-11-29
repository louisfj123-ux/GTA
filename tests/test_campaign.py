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
