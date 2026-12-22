import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
import campus
import media
import sample
import study
from seudaily.service import CourseService
from test_study import DEMO, LESSON, FakeCampus


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "course"
        shutil.copytree(DEMO, self.root)

    def test_offline_without_installed_packages(self):
        def command(*args):
            return subprocess.run(
                [
                    sys.executable,
                    "-S",
                    str(BASE / "scripts/study.py"),
                    "--root",
                    str(self.root),
                    *args,
                ],
                capture_output=True,
                check=True,
            )

        command("pack")
        results = command("search", "卷积", "--limit", "0")
        self.assertTrue(results.stdout)
        self.assertIn("data:audio/mp4;base64,", (self.root / "独立阅读版.html").read_text("utf-8"))

    def test_keywords(self):
        self.assertEqual(len(study.matches(self.root, "卷积")), 3)
        self.assertEqual(study.matches(self.root, "卷积不存在"), [])
        self.assertTrue(study.matches(self.root, "卷积不存在", True))
        self.assertFalse(study.matches(self.root, "predictions"))
        self.assertEqual(
            len(study.matches(self.root, "SIGNALS")), len(study.matches(self.root, "signals"))
        )
        with self.assertRaises(ValueError):
            study.matches(self.root, " ")

    def test_failed_pack_keeps_last_working_copy(self):
        target = self.root / "独立阅读版.html"
        previous = target.read_bytes()
        (self.root / "lessons" / "第02讲" / "audio.m4a").unlink()
        with self.assertRaises(ValueError):
            study.pack(self.root)
        self.assertEqual(previous, target.read_bytes())

    def test_checked_batch_import(self):
        drafts = self.root / "drafts"
        entries = study.collect(self.root)
        original = entries[0]["analysis"]["title"]
        for b in entries:
            b["analysis"]["title"] += "（已复核）"
            media.write(
                drafts / (b["id"] + ".json"), {"source": b["source"], "answer": b["analysis"]}
            )
        last = drafts / (entries[-1]["id"] + ".json")
        ok = media.read(last)
        media.write(last, dict(ok, source="outdated"))
        with self.assertRaises(ValueError):
            study.import_drafts(self.root)
        self.assertEqual(study.collect(self.root)[0]["analysis"]["title"], original)
        media.write(last, ok)
        study.import_drafts(self.root)
        self.assertEqual(study.collect(self.root)[0]["analysis"]["title"], original + "（已复核）")

    def test_changed_source_invalidates_note(self):
        path = self.root / "lessons" / LESSON.name / "blocks.json"
        data = media.read(path)
        data[0]["rows"][0]["text"] += "。"
        media.write(path, data)
        blocks = study.collect(self.root)
        self.assertIsNone(blocks[0]["analysis"])
        self.assertIsNotNone(blocks[1]["analysis"])

    def test_questions_require_real_quote(self):
        qpath = self.root / "questions.json"
        qa = media.read(qpath)
        qa[0]["sources"][0]["quote"] = "课堂从未说过的话"
        media.write(qpath, qa)
        with self.assertRaises(ValueError):
            study.build(self.root)

    def test_outline_duplicates_and_incomplete(self):
        path = self.root / "syllabus.json"
        outline = media.read(path)
        media.write(path, outline + outline)
        with self.assertRaises(ValueError):
            study.build(self.root)
        media.write(path, outline[:1])
        study.build(self.root)
        self.assertIn("待编排 2", (self.root / "overview.html").read_text("utf-8"))
        self.assertIn("新增片段", (self.root / "自学教材.md").read_text("utf-8"))

    def test_untrusted_script_text_is_data(self):
        path = self.root / "course.json"
        text = "</script><script>document.title=1</script>"
        media.write(path, dict(media.read(path), teacher=text, private_token="not-for-reader"))
        study.build(self.root)
        for name in ("index.html", "overview.html"):
            html = (self.root / name).read_text("utf-8")
            self.assertNotIn(text, html)
            self.assertNotIn("not-for-reader", html)

    def test_reject_parent_reference(self):
        file = self.root / "lessons" / LESSON.name / "blocks.json"
        original = media.read(file)
        for field, value in [
            ("lesson", ".."),
            ("image", "../p001.jpg"),
            ("id", "../../draft"),
            ("id", original[1]["id"]),
        ]:
            with self.subTest(field=field):
                media.write(file, [dict(original[0], **{field: value}), original[1]])
                with self.assertRaises(ValueError):
                    study.blocks(self.root)

    def test_no_embedded_symlink(self):
        image = self.root / "lessons" / LESSON.name / "p001.jpg"
        image.unlink()
        try:
            image.symlink_to(LESSON / "p001.jpg")
        except OSError:
            if sys.platform != "win32":
                self.skipTest("Symlinks not enabled")
            # A standard Windows account can create directory junctions without elevation.
            # Only point to our private copy of the synthetic lesson.
            lesson = image.parent
            lesson.rename(self.root / "original")
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", lesson.name, r"..\original"],
                cwd=lesson.parent,
                capture_output=True,
                check=True,
            )
            self.assertTrue((lesson / "blocks.json").is_file())
        with self.assertRaises(ValueError):
            study.blocks(self.root)

    def test_endpoint_boundary(self):
        with patch("httpx.post") as post:
            for endpoint in (
                "http://example.org",
                "http://localhost:80@example.invalid/v1",
                "https://nobody@example.invalid",
                "https://example.invalid?key=demo",
            ):
                with self.assertRaises(ValueError):
                    study.request_json([], endpoint)
            post.assert_not_called()

    def test_ingest_with_and_without_timing(self):
        root = self.root.parent / "new"
        args = SimpleNamespace(
            course="演示课",
            teacher="模拟教师",
            term="演示",
            lesson="第一讲",
            audio=LESSON / "audio.m4a",
            slides=LESSON / "slides.pdf",
            subtitles=LESSON / "segments.json",
            screen=None,
            model="unused",
            timing=LESSON / "timing.json",
        )
        with patch("media.transcribe") as transcribe:
            study.ingest(root, args)
            timed = study.collect(root)
            self.assertEqual([(b["page"], b["start"]) for b in timed], [(1, 0), (2, 15.02)])
            self.assertIn("移动平均", timed[0]["slide"])
            self.assertTrue(all(b["analysis"] is None for b in timed))
            with self.assertRaises(ValueError):
                study.ingest(root, args)
            args.lesson, args.timing = "第二讲", None
            study.ingest(root, args)
            self.assertTrue(
                all(
                    "推测" in b["method"] or not b["page"]
                    for b in study.collect(root)
                    if b["lesson"] == "第二讲"
                )
            )
            transcribe.assert_not_called()

    def test_bad_import_is_retryable(self):
        root = self.root.parent / "new"
        timing = self.root / "timing.json"
        media.write(timing, [[0, 1], [0, 2]])
        args = SimpleNamespace(
            course="演示",
            teacher="甲",
            term="测试",
            lesson="01",
            audio=LESSON / "audio.m4a",
            slides=LESSON / "slides.pdf",
            subtitles=LESSON / "segments.json",
            screen=None,
            model="unused",
            timing=timing,
        )
        with self.assertRaises(ValueError):
            study.ingest(root, args)
        self.assertFalse((root / "lessons" / "01").exists())
        args.timing = LESSON / "timing.json"
        study.ingest(root, args)
        self.assertEqual(len(study.collect(root)), 2)

    def test_timing_boundaries(self):
        row = {"start": 1, "end": 4, "text": "样例"}
        self.assertEqual(media.checked_rows([row], 3)[0]["end"], 3)
        for r in (
            dict(row, start=True),
            dict(row, start=3),
            dict(row, end=float("inf")),
            dict(row, end=20),
            dict(row, text=" "),
        ):
            with self.assertRaises(ValueError):
                media.checked_rows([r], 3)
        for events in ([[0, True]], [[0, 0]], [[0, 2]], [[0, 1], [0, None]], [[5, 1]], [[-1, 1]]):
            with self.assertRaises(ValueError):
                media.check_events(events, [{}], 5)

    def test_browser_login_has_no_terminal_password(self):
        env = {
            "SEUDAILY_USERNAME": "example",
            "SEUDAILY_PASSWORD": "example",
            "CVSTREAM_USERNAME": "legacy",
            "CVSTREAM_PASSWORD": "legacy",
        }
        with (
            patch.dict(os.environ, env),
            patch("campus.Path.home", return_value=self.root),
            patch.object(CourseService, "authorize", return_value={"status": "authorized"}) as auth,
            patch("builtins.input", side_effect=AssertionError),
        ):
            srv = campus.service(True)
            auth.assert_called_once()
            self.assertFalse(srv.username or srv.password)
            with srv._http() as client:
                self.assertFalse(client.session.username or client.session.password)
        name = sample.folder_name("课/程", "..\\教师")
        self.assertNotIn("/", name)
        self.assertNotIn("..", name)

    def test_retry_and_metadata(self):
        root = self.root.parent / "course-fetch"
        args = SimpleNamespace(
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
        with (
            patch.dict(os.environ, {}),
            patch.object(CourseService, "_http", return_value=FakeCampus()),
            patch("campus.capture", side_effect=TimeoutError) as capture,
        ):
            campus.fetch(args, root)
            self.assertEqual(capture.call_count, 2)
            self.assertEqual(len(media.read(root / "failures.json")), 2)
            meta = dict(media.read(root / "course.json"), lessonTitles={"example": "自定义"})
            media.write(root / "course.json", meta)
            args.retry, args.date = True, "2025-09-01"

            def complete(client, item, d, model):
                media.write(d / "blocks.json", ["saved"])
                return []

            capture.side_effect = complete
            campus.fetch(args, root)
            self.assertEqual(len(media.read(root / "failures.json")), 1)
            args.date = None
            campus.fetch(args, root)
            campus.fetch(args, root)
            self.assertFalse(media.read(root / "failures.json"))
            self.assertEqual(capture.call_count, 4)
            self.assertEqual(media.read(root / "course.json"), meta)
