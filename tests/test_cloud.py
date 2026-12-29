import os
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
import campus
import campus_network
import media
import sample
from seudaily import browser_runtime, campus_auth
from seudaily.service import CourseService
from test_study import LESSON, FakeCampus


class CloudLauncher(unittest.TestCase):
    def launch(self, *flags):
        with (
            patch.dict(os.environ, {}),
            patch.object(sys, "argv", ["sample.py", "示例", "王老师", *flags]),
            patch.object(CourseService, "_http", return_value=FakeCampus()),
            patch.object(CourseService, "authorize", return_value={"status": "authorized"}),
            patch.object(Path, "home", return_value=Path.cwd()),
        ):
            sample.sample()

    def test_teachers_without_name_or_media(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            patch.dict(os.environ, {}),
            patch.object(Path, "home", return_value=Path.cwd()),
            patch.object(sys, "argv", ["sample.py", "示例", "--teachers"]),
            patch.object(CourseService, "_http", return_value=FakeCampus()),
            patch.object(CourseService, "authorize", return_value={"status": "authorized"}),
            patch.object(CourseService, "_lessons") as lessons,
            patch.object(campus, "capture") as capture,
            patch("builtins.input", side_effect=AssertionError("unexpected teacher prompt")),
            redirect_stdout(StringIO()) as out,
        ):
            sample.sample()
            lessons.assert_not_called()
            capture.assert_not_called()
            self.assertFalse(Path("data").exists())
            self.assertIn("王老师 --class-id 234", out.getvalue())
            self.assertIn("张老师 --class-id 235", out.getvalue())

    def test_teachers_groups_co_teaching_only_on_exact_course(self):
        rows = [
            {"title": "装箱", "teacher": "甲、乙", "teclId": 1},
            {"title": "装箱", "teacher": "乙, 丙", "teclId": 1},
            {"title": "装箱实践", "teacher": "丁", "teclId": 2},
            {"title": "装箱", "teacher": "甲", "teclId": 3},
        ]
        with patch.object(campus, "service") as provider, redirect_stdout(StringIO()) as out:
            srv = provider.return_value
            srv._search.return_value = (rows, {"found": True, "selectedSemester": "模拟学期"})
            sample.list_teachers("装箱", "模拟学期")
            self.assertIn("甲、乙、丙 --class-id 1", out.getvalue())
            self.assertNotIn("丁", out.getvalue())
            self.assertEqual(out.getvalue().count("--class-id"), 2)
            self.assertEqual(srv._search.call_args.args[1:], ("装箱", "模拟学期"))
            srv._lessons.assert_not_called()
            with self.assertRaises(ValueError):
                sample.list_teachers("别的课", "模拟学期")
            srv._search.return_value = ([], {"found": False})
            with self.assertRaises(ValueError):
                sample.list_teachers("装箱", "其他学期")

    def test_teachers_does_not_expand_explicit_filter(self):
        with patch.object(campus, "service") as provider:
            with self.assertRaises(ValueError):
                self.launch("--teachers")
            provider.assert_not_called()

    def test_list_is_read_only_for_courses(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            patch.object(campus, "capture") as capture,
        ):
            self.launch("--list")
            capture.assert_not_called()
            self.assertFalse(Path("data").exists())

    def test_semester_resumes_without_repeat_media(self):
        import shutil

        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            patch.object(
                campus,
                "download",
                side_effect=lambda url, path: shutil.copyfile(LESSON / "audio.m4a", path),
            ) as download,
        ):
            self.launch("--semester")
            self.launch("--semester", "--class-id", "234")
            self.assertEqual(download.call_count, 2)
            roots = list(Path("data").glob("*/*/overview.html"))
            self.assertEqual(len(roots), 1)
            root = roots[0].parent
            self.assertEqual(media.read(root / "course.json")["classId"], "234")
            self.assertEqual(len(list(root.glob("lessons/*/audio.m4a"))), 2)
            self.assertEqual(media.read(root / "failures.json"), [])

    def test_valid_destinations_only(self):
        self.assertTrue(campus_network.CAMPUS_HOST.fullmatch("cvs.seu.edu.cn:443"))
        for bad in (
            "example.org:443",
            "seu.edu.cn.invalid:443",
            "seu.edu.cn:80",
            "bad@seu.edu.cn:443",
            "127.0.0.1:443",
        ):
            self.assertFalse(campus_network.CAMPUS_HOST.fullmatch(bad))

    def test_interface_is_scoped(self):
        old = campus_auth.campus_proxy
        with patch.object(campus_network, "interface_config", return_value=(1, "127.0.0.1")):
            with campus_network.campus_network("en0"):
                url = campus_network.media_proxy.get()
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                self.assertEqual(campus_auth.campus_proxy(), url)
                self.assertEqual(browser_runtime.campus_proxy(), url)
        self.assertIsNone(campus_network.media_proxy.get())
        self.assertIs(campus_auth.campus_proxy, old)

    def test_interface_opt_in(self):
        with patch.object(campus_network, "interface_config") as config:
            with campus_network.campus_network():
                self.assertIsNone(campus_network.media_proxy.get())
            config.assert_not_called()
        with patch.object(sys, "platform", "darwin"), self.assertRaises(ValueError):
            campus_network.interface_config("../bad")

    def test_no_stream_is_pending_until_next_run(self):
        import shutil

        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            patch.object(FakeCampus, "play", return_value={"courseVodViewList": None}) as play,
            patch.object(
                campus,
                "download",
                side_effect=lambda url, path: shutil.copyfile(LESSON / "audio.m4a", path),
            ) as download,
        ):
            with self.assertRaisesRegex(ValueError, "暂无已完成"):
                self.launch("--semester")
            root = next(Path("data").glob("*/*/failures.json")).parent
            self.assertEqual(
                [code for key, code in media.read(root / "failures.json")],
                ["ReplayUnavailable"] * 2,
            )
            self.assertFalse((root / "lessons").exists())
            download.assert_not_called()
            play.return_value = {"courseVodViewList": [{"url": "fake", "viewNum": 5}]}
            self.launch("--semester")
            self.assertEqual(download.call_count, 2)
            self.assertEqual(media.read(root / "failures.json"), [])

    def test_resume_legacy_course_only_for_the_same_class(self):
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            meta = {"course": "示例", "teacher": "示例教师", "term": "演示学期", "classId": "1"}
            legacy = Path("data/示例-示例教师/演示学期")
            media.write(legacy / "course.json", {**meta, "lessonTitles": {}})
            self.assertEqual(campus.term_root(meta), legacy)
            self.assertNotEqual(campus.term_root({**meta, "classId": "2"}), legacy)

    def test_streamed_audio_needs_no_disk_video(self):
        import re

        import httpx
        import stream_audio

        payload = (LESSON / "audio.m4a").read_bytes()

        def serve(request):
            start, stop = map(int, re.findall(r"\d+", request.headers["Range"]))
            stop = min(stop, len(payload) - 1)
            return httpx.Response(
                206,
                headers={"Content-Range": f"bytes {start}-{stop}/{len(payload)}"},
                content=payload[start : stop + 1],
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(stream_audio.RemoteMovie, "chunk_size", 8192),
            patch.object(
                httpx, "Client", return_value=httpx.Client(transport=httpx.MockTransport(serve))
            ),
        ):
            folder = Path(tmp)
            stream_audio.extract("https://example.invalid/video.mp4", folder, None)
            self.assertEqual([f.name for f in folder.iterdir()], ["audio.m4a"])
            self.assertAlmostEqual(media.audio(None, folder), media.audio(None, LESSON), delta=0.2)

    def test_bad_range_does_not_create_audio(self):
        import httpx
        import stream_audio

        def serve(request):
            return httpx.Response(206, headers={"Content-Range": "bytes 0-8/9"}, content=b"bad")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                httpx, "Client", return_value=httpx.Client(transport=httpx.MockTransport(serve))
            ),
        ):
            folder = Path(tmp)
            with self.assertRaises(ValueError):
                stream_audio.extract("https://example.invalid/video.mp4", folder, None)
            self.assertEqual(list(folder.iterdir()), [])
