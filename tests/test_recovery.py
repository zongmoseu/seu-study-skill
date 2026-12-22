"""Offline regressions for interrupted collections and earlier local output."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))

import campus
import campus_network
import connection
import media
import sample
import study
from seudaily.campus_auth import CampusAuthError
from seudaily.campus_endpoints import UI_URL
from seudaily.service import CourseService
from test_study import DEMO, LESSON, FakeCampus


class LegacyNotes(unittest.TestCase):
    def test_reference_only_extra_needs_review_without_rewriting_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "课程"
            shutil.copytree(DEMO, root)
            answer = study.collect(root)[0]["analysis"]
            path = root / "lessons" / LESSON.name / "blocks.json"
            raw = media.read(path)
            raw[0].update(
                referenceOnly=True, image="", slide="", method="平台翻页时间 · 按字幕中点定位"
            )
            media.write(path, raw)
            block = study.blocks(root)[0]
            detail = "待查的旧版口头补充"
            answer["extra"] = [{"quote": block["rows"][0]["text"], "detail": detail}]
            answer["review"] = ["原有疑问"]
            note = root / "notes" / (block["id"] + ".json")
            saved = {"source": study.stamp(block), "answer": answer}
            media.write(note, saved)
            before = note.read_bytes()
            study.build(root)
            study.pack(root)
            self.assertEqual(len(study.matches(root, detail)), 1)
            review = (root / "待核对.md").read_text("utf-8")
            self.assertIn(detail, review)
            self.assertIn("原有疑问", review)
            self.assertNotIn(detail, (root / "口头补充.md").read_text("utf-8"))
            with self.assertRaisesRegex(ValueError, "补充"):
                study.save_note(root, block, answer)
            self.assertEqual(note.read_bytes(), before)
            answer["extra"][0]["quote"] = "伪造原话"
            media.write(note, saved)
            with self.assertRaisesRegex(ValueError, "逐字引文"):
                study.collect(root)


class Collection(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = home / "输出"
        self.log = self.root / "failures.json"
        self.meta = self.root / "course.json"
        self.client = FakeCampus()
        self.enterContext(patch.dict(os.environ, {}))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch.object(CourseService, "_http", return_value=self.client))
        self.enterContext(
            patch.object(CourseService, "authorize", return_value={"status": "authorized"})
        )
        self.args = SimpleNamespace(
            login=False,
            course="示例",
            teacher="王老师",
            term="current",
            class_id=None,
            date=None,
            list=False,
            retry=False,
            model="small",
        )

    def launch(self, *flags, choice="1"):
        argv = ["sample.py", "示例", "王老师", "--root", str(self.root), *flags]
        with patch.object(sys, "argv", argv), patch("builtins.input", return_value=choice):
            sample.sample()

    def test_single_mode_bound_even_before_first_file(self):
        with patch.object(campus, "capture", side_effect=httpx.ReadTimeout("test")) as capture:
            with self.assertRaises(httpx.ReadTimeout):
                self.launch()
            before = self.meta.read_bytes()
            with self.assertRaisesRegex(ValueError, "单节"):
                self.launch("--semester")
            with self.assertRaisesRegex(ValueError, "课次"):
                self.launch(choice="2")
            self.assertFalse(self.log.exists())
            self.assertEqual(self.meta.read_bytes(), before)
            with self.assertRaises(httpx.ReadTimeout):
                self.launch()
            self.assertEqual(capture.call_count, 2)

    def test_single_and_legacy_zip_reject_semester(self):
        with patch.object(
            campus,
            "download",
            side_effect=lambda url, path: shutil.copyfile(LESSON / "audio.m4a", path),
        ):
            self.launch()
            for legacy in (False, True):
                if legacy:
                    meta = media.read(self.meta)
                    del meta["collectionMode"], meta["singleLesson"]
                    media.write(self.meta, meta)
                before = self.meta.read_bytes()
                with self.assertRaisesRegex(ValueError, "单节"):
                    campus.fetch(self.args, self.root)
                self.assertFalse(self.log.exists())
                self.assertEqual(self.meta.read_bytes(), before)
            del meta["classId"]
            media.write(self.meta, meta)
            self.launch()
            self.assertEqual(media.read(self.meta)["classId"], "234")

    def test_one_date_term_keeps_mode_even_with_one_lesson(self):
        self.args.date = "2025-09-02"
        with patch.object(
            campus,
            "download",
            side_effect=lambda url, path: shutil.copyfile(LESSON / "audio.m4a", path),
        ):
            campus.fetch(self.args, self.root)
            with self.assertRaisesRegex(ValueError, "单节"):
                self.launch()
            meta = media.read(self.meta)
            del meta["collectionMode"]
            media.write(self.meta, meta)
            with self.assertRaisesRegex(ValueError, "单节"):
                self.launch()
            campus.fetch(self.args, self.root)
            self.assertEqual(media.read(self.meta)["collectionMode"], "semester")

    def test_denied_screen_is_retryable_and_audio_is_reused(self):
        self.args.date = "2025-09-01"
        self.client.play = lambda cid: {
            "courseVodViewList": [{"viewNum": 5, "url": "audio"}, {"viewNum": 1, "url": "screen"}]
        }
        requests = []

        def download(url, path):
            requests.append(url)
            if url == "screen" and not self.args.retry:
                raise connection.MediaDenied("403")
            shutil.copyfile(LESSON / "audio.m4a", path)

        with (
            patch.object(campus, "download", side_effect=download),
            patch.object(media, "timeline", return_value=[[0, 1], [15, 2]]),
        ):
            campus.fetch(self.args, self.root)
            [(key, reason)] = media.read(self.log)
            self.assertEqual(reason, "MediaDenied")
            target = self.root / "lessons" / key
            self.assertTrue((target / "audio.m4a").is_file())
            self.assertFalse((target / "blocks.json").exists())
            self.args.retry = True
            campus.fetch(self.args, self.root)
            self.assertTrue((target / "blocks.json").is_file())
            self.assertFalse(media.read(self.log))
            self.assertEqual(requests, ["audio", "screen", "screen"])

    def check_interruption(self, error):
        lessons = [
            dict(date=f"2025-09-0{i}", time="08:00", sequence=i, courseId=i) for i in (1, 2, 3)
        ]
        keys = [campus.lesson_key(item) for item in lessons]
        calls = []

        def capture(client, item, d, model):
            calls.append(item["courseId"])
            if len(calls) == 2:
                raise error
            media.write(d / "blocks.json", ["done"])
            return []

        with (
            patch.object(CourseService, "_lessons", return_value=lessons),
            patch.object(campus, "capture", side_effect=capture),
            patch.object(sample, "build") as build,
        ):
            with self.assertRaises(type(error)):
                self.launch("--semester")
            build.assert_not_called()
            self.assertEqual(calls, [1, 2])
            self.assertEqual(
                dict(media.read(self.log)), {keys[1]: type(error).__name__, keys[2]: "NotStarted"}
            )
            self.args.retry = True
            campus.fetch(self.args, self.root)
            self.assertEqual(calls, [1, 2, 2, 3])
            self.assertEqual(media.read(self.log), [])

    def test_network_interruption(self):
        self.check_interruption(httpx.ReadTimeout("private"))

    def test_session_interruption(self):
        self.check_interruption(CampusAuthError("expired", "private"))


class ScopedDoctor(unittest.TestCase):
    def test_dns_python_browser_follow_same_interface(self):
        config = (1, "127.0.0.1")
        with (
            patch.object(sys, "argv", ["sample.py", "--doctor", "--campus-interface", "en0"]),
            patch.object(campus_network, "interface_config", return_value=config) as interface,
            patch.object(campus_network, "resolve", return_value="127.0.0.1") as resolve,
            patch.object(connection.socket, "getaddrinfo") as system_dns,
            patch.object(httpx, "Client") as client,
            patch("playwright.sync_api.sync_playwright"),
            patch("seudaily.browser_runtime.launch_browser") as launch,
        ):
            client.return_value.__enter__.return_value.get.return_value = httpx.Response(
                200, text='<div id="app"></div>'
            )
            browser = launch.return_value
            browser.new_page.return_value.url = UI_URL
            sample.sample()
            interface.assert_called_once_with("en0")
            resolve.assert_called_once_with(connection.PORTAL, *config)
            system_dns.assert_not_called()
            client.assert_called_once()
            options = client.call_args.kwargs
            self.assertFalse(options["trust_env"])
            self.assertTrue(options["proxy"].startswith("http://127.0.0.1:"))
            browser.new_page.assert_called_once_with(proxy={"server": options["proxy"]})
            self.assertIsNone(campus_network.media_proxy.get())

    def test_scoped_dns_failure_stops_before_default_route(self):
        with (
            patch.object(sys, "argv", ["sample.py", "--doctor", "--campus-interface", "en0"]),
            patch.object(campus_network, "interface_config", return_value=(1, "127.0.0.1")),
            patch.object(campus_network, "resolve", side_effect=OSError("private")),
            patch.object(connection.socket, "getaddrinfo") as system_dns,
            patch.object(connection, "http_check") as check,
            patch.object(connection, "browser_check") as browser,
            patch.object(connection, "windows_route"),
            self.assertRaises(SystemExit) as exit_code,
        ):
            sample.sample()
        self.assertEqual(exit_code.exception.code, 1)
        system_dns.assert_not_called()
        check.assert_not_called()
        browser.assert_not_called()
        self.assertIsNone(campus_network.media_proxy.get())

    def test_invalid_interface_never_falls_back(self):
        with (
            patch.object(sys, "argv", ["sample.py", "--doctor", "--campus-interface", "invalid"]),
            patch.object(connection, "http_check") as check,
            patch.object(connection, "browser_check"),
            patch.object(connection.socket, "getaddrinfo"),
            patch.object(connection, "windows_route"),
            self.assertRaises(ValueError),
        ):
            sample.sample()
        check.assert_not_called()
