"""Тесты расшифровки YouTube без сети. Запуск: cd clodex-mcp && python -m unittest test_youtube"""
import os
import sys
import tempfile
import unittest

TMP = tempfile.mkdtemp(prefix="clodex-yt-test-")
os.environ.update(CLODEX_WORKDIR=os.path.join(TMP, "Claude_AI"), CLODEX_CACHE=os.path.join(TMP, "cache"))
os.makedirs(os.environ["CLODEX_WORKDIR"], exist_ok=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clodex_youtube as Y  # noqa: E402
from clodex_access import GuardError  # noqa: E402

VTT = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.000 align:start position:0%
hello<00:00:00.500><c> everyone</c>

00:00:02.000 --> 00:00:02.010 align:start position:0%
hello everyone

00:00:02.010 --> 00:00:04.000 align:start position:0%
hello everyone
today we build a scene.

00:01:05.000 --> 00:01:07.000
next part &amp; more
"""


class FakeYDL:
    info = None
    calls = 0

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        FakeYDL.calls += 1
        return FakeYDL.info

    def urlopen(self, url):
        class R:
            def read(self_inner):
                return VTT.encode()
        return R()


class TestYouTube(unittest.TestCase):
    def test_video_id(self):
        for u in ("https://youtu.be/2cIeQKsMo6Q?is=5SBrE8WWuQRoejNh", "https://www.youtube.com/watch?v=2cIeQKsMo6Q&t=10",
                  "youtube.com/shorts/2cIeQKsMo6Q", "https://m.youtube.com/watch?feature=x&v=2cIeQKsMo6Q", "2cIeQKsMo6Q"):
            self.assertEqual(Y.video_id(u), "2cIeQKsMo6Q", u)
        for bad in ("https://evil.com/watch?v=2cIeQKsMo6Q", "file:///etc/passwd", "--exec rm", ""):
            with self.assertRaises(GuardError):
                Y.video_id(bad)

    def test_parse_vtt_dedup(self):
        cues = Y.parse_vtt(VTT)
        self.assertEqual([s for _, s in cues], ["hello everyone", "today we build a scene.", "next part & more"])
        text = Y.paragraphs(cues)
        self.assertTrue(text.startswith("[00:00] hello everyone today we build a scene."))
        self.assertIn("[01:05] next part & more", text)

    def test_pick_track(self):
        info = {"language": "en", "subtitles": {"live_chat": [{}]},
                "automatic_captions": {"en-orig": [{"ext": "vtt"}], "ru": [{"ext": "vtt"}], "en": [{"ext": "vtt"}]}}
        self.assertEqual(Y.pick_track(info, ["ru", "en"])[:2], ("en-orig", "авто"))
        info["subtitles"]["ru-RU"] = [{"ext": "vtt"}]
        self.assertEqual(Y.pick_track(info, ["ru", "en"])[:2], ("ru-RU", "ручные"))
        self.assertIsNone(Y.pick_track({"subtitles": {}, "automatic_captions": {}}, ["ru"]))

    def test_transcript_and_cache(self):
        FakeYDL.info = {"title": "Demo", "channel": "Chan", "duration": 70, "upload_date": "20261201",
                        "language": "en", "chapters": [{"start_time": 0, "title": "Intro"}], "description": "desc",
                        "subtitles": {}, "automatic_captions": {"en-orig": [{"ext": "vtt", "url": "u"}]}}
        FakeYDL.calls = 0
        out = Y.transcript("https://youtu.be/AAAAAAAAAAA", ydl_factory=FakeYDL)
        self.assertIn("Видео: Demo", out)
        self.assertIn("[00:00] Intro", out)
        self.assertIn("автосубтитры", out)
        self.assertIn("today we build a scene.", out)
        Y.transcript("AAAAAAAAAAA", offset=5, ydl_factory=FakeYDL)       # из кэша
        self.assertEqual(FakeYDL.calls, 1)
        part = Y.transcript("AAAAAAAAAAA", offset=0, limit=1000, ydl_factory=FakeYDL)
        self.assertNotIn("offset=", part)                                 # текст короче лимита

    def test_too_long_and_no_subs(self):
        FakeYDL.info = {"duration": 5 * 3600, "subtitles": {}, "automatic_captions": {}}
        with self.assertRaises(GuardError):
            Y.transcript("BBBBBBBBBBB", ydl_factory=FakeYDL)
        FakeYDL.info = {"duration": 60, "subtitles": {}, "automatic_captions": {}}
        with self.assertRaises(GuardError):
            Y.transcript("CCCCCCCCCCC", ydl_factory=FakeYDL)

    def test_bad_langs(self):
        with self.assertRaises(GuardError):
            Y.transcript("DDDDDDDDDDD", langs="ru;rm -rf", ydl_factory=FakeYDL)


if __name__ == "__main__":
    unittest.main()
