import copy
import shutil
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
import study
from seudaily.campus_endpoints import COURSE_ENDPOINTS
from seudaily.service import CourseService

DEMO = BASE / "示例课程"
LESSON = DEMO / "lessons" / "第01讲"


class FakeCampus:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get(self, path, params=None):
        if path == COURSE_ENDPOINTS["terms"]:
            return [{"id": 7, "acyeCode": "2025-2026", "acteTerm": 1, "currentTerm": True}]
        if path == COURSE_ENDPOINTS["slides"]:
            return {"data": {"docList": [{}, {}]}}
        raise AssertionError(path)

    def records(self, path, params):
        if path == COURSE_ENDPOINTS["search"] and params["acteId"] == 7:
            return [
                {"teclId": 234, "subjName": "示例", "teacNames": ["王老师"]},
                {"teclId": 235, "subjName": "示例", "teacNames": ["张老师"]},
            ]
        if path == COURSE_ENDPOINTS["lessons"] and params["teclIds"] == 234:
            return [
                {"id": i, "courBeginTime": f"2025-09-0{i} 08:00", "letiNumber": 1} for i in (1, 2)
            ]
        raise AssertionError(path)

    def play(self, cid):
        return {"courseVodViewList": [{"url": "fake", "viewNum": 5}]}

    def subtitle(self, cid):
        rows = media.read(LESSON / "segments.json")
        return {
            "data": {
                "afterAssemblyList": [
                    {"res": r["text"], "time": f"{r['start']}-{r['end']}"} for r in rows
                ]
            }
        }

    def save_slides(self, cid, path):
        shutil.copyfile(LESSON / "slides.pdf", path)


class StudyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_campus(self):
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
            patch.object(CourseService, "_http", return_value=FakeCampus()),
            patch.object(
                campus,
                "download",
                side_effect=lambda url, file: shutil.copyfile(LESSON / "audio.m4a", file),
            ) as get,
        ):
            campus.fetch(args, self.root)
            campus.fetch(args, self.root)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(len(list(self.root.glob("lessons/*/audio.m4a"))), 2)
            self.assertEqual(media.read(self.root / "course.json")["classId"], "234")
            study.build(self.root)
            self.assertTrue((self.root / "index.html").exists())

    def test_examples_and_quotes(self):
        data = study.collect(DEMO)
        self.assertEqual([b["page"] for b in data], [1, 2, 1, 2])
        self.assertEqual(sum(len(b["analysis"]["exam"]) for b in data), 3)
        b = data[1]
        ans = copy.deepcopy(b["analysis"])
        ans["exam"][0]["quote"] = "绝对不会考这章"
        with self.assertRaises(ValueError):
            study.validate(b, ans)
        self.assertNotIn("可能要求判断", (DEMO / "考试原话.md").read_text("utf-8"))

    def test_export_and_outline(self):
        shutil.copytree(DEMO, self.root, dirs_exist_ok=True)
        data = study.collect(self.root)
        answers = [x["analysis"] for x in data]
        for path in (self.root / "notes").glob("*.json"):
            path.unlink()
        chapters = [{"title": "测试", "intro": "导读", "ids": [b["id"] for b in data[::-1]]}]
        opts = SimpleNamespace(id=None, limit=None, answer=None, endpoint="https://example.invalid")
        with patch.object(study, "request_json", side_effect=answers + [{"chapters": chapters}]):
            study.analyze(self.root, opts)
        study.build(self.root)
        book = (self.root / "自学教材.md").read_text("utf-8")
        self.assertLess(book.index("输出长度"), book.index("平均的作用"))
        self.assertIn("AI 变式", (self.root / "例题册.md").read_text("utf-8"))
        self.assertIn("温度计", (self.root / "口头补充.md").read_text("utf-8"))

    def test_timed_figures(self):
        shutil.copytree(DEMO, self.root, dirs_exist_ok=True)
        b = study.blocks(self.root)[0]
        ans = study.collect(self.root)[0]["analysis"]
        fig = {"file": "sample.jpg", "caption": "参考图", "time": 0}
        ans["figures"] = [fig]
        for bad in (-1, True, "0", b["end"] + 1, float("nan")):
            fig["time"] = bad
            with self.assertRaises(ValueError):
                study.validate(b, ans)
        fig["time"] = 0
        shutil.copy(
            self.root / "lessons" / b["lesson"] / b["image"],
            self.root / "lessons" / b["lesson"] / fig["file"],
        )
        study.save_note(self.root, b, ans)
        study.build(self.root)
        self.assertIn("audio.m4a#t=0)　*参考图*", (self.root / "逐页讲义.md").read_text("utf-8"))
        b.update(pageLabel="教材第 1 章第 3 页")
        self.assertIn(b["pageLabel"], study.origin(b))

    def test_example_figures(self):
        shutil.copytree(DEMO, self.root, dirs_exist_ok=True)
        b = study.blocks(self.root)[0]
        ans = study.collect(self.root)[0]["analysis"]
        ans["figures"] = [{"file": name, "caption": name} for name in ("one.jpg", "two.jpg")]
        problem = dict.fromkeys(study.EXAMPLE, "")
        problem.update(figureFiles=["missing.jpg"])
        ans["examples"] = [problem]
        with self.assertRaises(ValueError):
            study.validate(b, ans)
        problem["figureFiles"] = ["two.jpg"]
        for fig in ans["figures"]:
            d = self.root / "lessons" / b["lesson"]
            shutil.copy(d / b["image"], d / fig["file"])
        study.save_note(self.root, b, ans)
        study.build(self.root)
        result = (self.root / "例题册.md").read_text("utf-8")
        self.assertIn("two.jpg", result)
        self.assertNotIn("one.jpg", result)
        self.assertNotIn("figureFiles", result)

    def test_time(self):
        self.assertEqual(media.official([{"res": "甲", "bg": 1234, "ed": 2000}])[0]["start"], 1.234)
        self.assertFalse(media.official([{"res": "无时间"}]))
        file = self.root / "input.srt"
        file.write_text("1\n00:01:04,200 --> 00:01:07,500\n测试\n", "utf-8")
        self.assertEqual(media.subtitles(file)[0]["start"], 64.2)

    def test_missing_and_backtrack(self):
        rows = [{"start": i, "end": i + 1, "text": "测试"} for i in range(4)]
        pages = [{"page": i, "slide": ""} for i in (1, 2)]
        b = media.align(self.root, rows, pages, [[1, 1], [2, 2], [3, 1]], "指定时间轴")
        self.assertEqual([x["page"] for x in b], [None, 1, 2, 1])

    def test_restricted_uses_only_visible_seek_times(self):
        from seudaily.course_http import CourseAPIError

        c = FakeCampus()
        c.play = lambda cid: {"courseVodViewList": [{"url": "fake", "viewNum": 1}]}
        docs = [
            {"showFlag": True, "imageSeekTime": t, "imageUrl": "private", "ocrText": "private"}
            for t in (0, 3)
        ]
        c.get = lambda *args: {"data": {"docList": docs}}
        d = self.root / "lessons" / "sample"
        d.mkdir(parents=True)
        shutil.copy(LESSON / "audio.m4a", d / "audio.m4a")
        with (
            patch.object(c, "save_slides", side_effect=CourseAPIError("denied", forbidden=True)),
            patch.object(campus, "download") as download,
        ):
            campus.capture(c, {"courseId": 1}, d, "small")
            download.assert_not_called()
        self.assertEqual(media.read(d / "markers.json"), [[0, 1], [3, 2]])
        b = study.blocks(self.root)[0]
        self.assertIn("平台画面", study.origin(b))
        self.assertFalse(b["image"] or b["slide"])
        self.assertFalse(list(d.glob("*.jpg")))
        self.assertFalse(campus.slide_markers(docs[::-1]))
        self.assertFalse(campus.slide_markers([{"showFlag": False, "imageSeekTime": 1}]))
        self.assertFalse(campus.slide_markers([{"showFlag": True, "imageSeekTime": None}]))

    def test_local_figure(self):
        shutil.copytree(DEMO, self.root, dirs_exist_ok=True)
        b = study.blocks(self.root)[0]
        a = study.collect(self.root)[0]["analysis"]
        a["figures"] = [{"file": "../image.jpg", "caption": "练习图"}]
        with self.assertRaises(ValueError):
            study.validate(b, a)
        a["figures"][0]["file"] = b["image"]
        a["review"] = ["这条公式待核"]

        study.save_note(self.root, b, a)
        study.build(self.root)
        self.assertIn("这条公式待核", (self.root / "待核对.md").read_text("utf-8"))
        for name in ["逐页讲义.md", "自学教材.md", "index.html"]:
            self.assertIn("练习图", (self.root / name).read_text("utf-8"))

    def test_pack_includes_only_referenced_media(self):
        shutil.copytree(DEMO, self.root, dirs_exist_ok=True)
        lesson = self.root / "lessons" / LESSON.name
        (lesson / "private.png").write_bytes(b"private")
        shutil.copy(lesson / "p001.jpg", lesson / "diagram.jpg")
        b = study.blocks(self.root)[0]
        a = study.collect(self.root)[0]["analysis"]
        a["figures"] = [{"file": "diagram.jpg", "caption": "测试"}]
        study.save_note(self.root, b, a)
        with patch.object(sys, "argv", ["study.py", "--root", str(self.root), "pack"]):
            study.main()
        html = (self.root / "独立阅读版.html").read_text("utf-8")
        self.assertIn("diagram.jpg", html)
        self.assertIn("data:audio/mp4;base64,", html)
        self.assertNotIn("private.png", html)

    def test_decline_bad_host(self):
        with self.assertRaises(ValueError):
            campus.download("https://seu.edu.cn.invalid/file", self.root / "a")


if __name__ == "__main__":
    unittest.main()
