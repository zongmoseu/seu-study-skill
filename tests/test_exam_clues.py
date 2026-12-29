import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
import exam_clues
from media import quote_time, read, write


def row(start, end, text):
    return {"start": start, "end": end, "text": text}


class ExamClues(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "course"
        self.d = self.root / "lessons" / "第一讲"
        self.d.mkdir(parents=True)

    def run_cli(self, *args):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                str(BASE / "scripts/study.py"),
                "--root",
                str(self.root),
                "exam-clues",
                *args,
            ],
            capture_output=True,
            check=True,
        )

    def lesson(self, **kw):
        return exam_clues.scan(self.root, **kw)["lessons"][0]

    def test_demo_only_transcript_and_decimal_cues(self):
        shutil.rmtree(self.root)
        shutil.copytree(BASE / "示例课程", self.root)
        previous = {
            p: p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file() and p.stem not in {"考点线索", "考试原话与录音定位", "考点复习文档"}
        }
        result = self.run_cli()
        self.assertNotIn("长度公式".encode(), result.stdout)
        self.assertEqual(previous, {p: p.read_bytes() for p in previous})
        data = read(self.root / "考点线索.json")
        first, second = data["lessons"]
        self.assertEqual([len(first["hits"]), len(second["hits"])], [1, 2])
        hit = second["hits"][-1]
        self.assertEqual(hit["start"], 26.86)
        self.assertIn("不考", hit["terms"])
        self.assertIn("要会用", hit["terms"])
        b = read(self.root / "lessons/第02讲/blocks.json")[-1]
        self.assertEqual(hit["matched"][0]["block"], b["id"])
        quote = hit["matched"][0]["text"]
        self.assertEqual(quote_time(b, quote, hit["start"]), 26.86)
        with self.assertRaises(ValueError):
            quote_time(b, quote, 26)
        self.run_cli("--term", "期末", "--only-terms")
        self.assertTrue(all(not x["hits"] for x in read(self.root / "考点线索.json")["lessons"]))

    def test_split_terms_keep_rows_and_adjacent_context(self):
        rows = [
            row(0, 1, "太早"),
            row(5, 6, "怎么装？"),
            row(6, 7, "期"),
            row(7.25, 9, "末不考推导"),
            row(9, 11, "但要会算。"),
            row(40, 45, "另一题"),
        ]
        write(self.d / "segments.json", rows)
        write(
            self.d / "blocks.json",
            [
                {"lesson": self.d.name, "id": f"b{i}", "rows": part, "slide": "重点，必考"}
                for i, part in enumerate([rows[:3], rows[3:]])
            ],
        )
        lesson = self.lesson(terms=["期末", "不考"], only=True, context=2)
        self.assertEqual(len(lesson["hits"]), 1)
        hit = lesson["hits"][0]
        self.assertEqual(hit["terms"], ["不考", "期末"])
        self.assertEqual([r["text"] for r in hit["matched"]], ["期", "末不考推导"])
        self.assertEqual([r["block"] for r in hit["matched"]], ["b0", "b1"])
        self.assertEqual([r["text"] for r in hit["before"]], ["怎么装？"])
        self.assertEqual([r["text"] for r in hit["after"]], ["但要会算。"])
        self.assertFalse(lesson["audio"])

    def test_negative_phrase_does_not_add_affirmative_tag(self):
        write(
            self.d / "segments.json",
            [row(0, 2, "不会考换算"), row(2, 4, "不需要考证明"), row(4, 6, "会考作图")],
        )
        hits = self.lesson()["hits"]
        self.assertEqual([h["terms"] for h in hits], [["不会考"], ["不需要考"], ["会考"]])
        self.assertEqual(len(self.lesson(terms=["会考"], only=True)["hits"]), 2)

    def test_no_bridge_across_lessons_or_silence(self):
        write(self.d / "segments.json", [row(0, 1, "期"), row(6, 7, "末"), row(7, 8, "期")])
        write(self.d.parent / "第二讲" / "segments.json", [row(0, 1, "末")])
        data = exam_clues.scan(self.root, ["期末"], True)
        self.assertFalse(any(entry["hits"] for entry in data["lessons"]))

    def test_false_positives_custom_literals_and_no_context(self):
        write(
            self.d / "segments.json",
            [
                row(0, 1, "不考虑重点实验室"),
                row(2, 3, "只考察现象"),
                row(3, 4, "Ｎ + １"),
                row(4, 5, ".*"),
            ],
        )
        self.assertFalse(self.lesson()["hits"])
        hits = self.lesson(terms=["不考", "n+1", ".*"], only=True, context=0)["hits"]
        self.assertEqual([h["start"] for h in hits], [0, 3, 4])
        self.assertFalse(any(h["before"] or h["after"] for h in hits))

    def test_transcript_wins_over_stale_notes_slides_and_blocks(self):
        write(self.d / "segments.json", [row(1.1, 2, "本次考试")])
        write(
            self.d / "blocks.json",
            [{"lesson": self.d.name, "id": "old", "rows": [row(0, 1, "不考")], "slide": "期末"}],
        )
        write(self.root / "notes" / "old.json", {"exam": [{"quote": "必考"}]})
        item = self.lesson()
        self.assertTrue(any("不一致" in s for s in item["issues"]))
        self.assertEqual(item["hits"][0]["terms"], ["考试"])
        self.assertNotIn("block", item["hits"][0]["matched"][0])
        (self.d / "segments.json").unlink()
        self.assertEqual(self.lesson()["source"], "blocks")

    def test_gaps_and_platform_fallback_without_sensitive_metadata(self):
        write(
            self.d / "official.json",
            [{"time": "00:01.24-00:03.2", "res": "期末", "private": "HIDDEN"}],
        )
        write(self.root / "failures.json", [["第二讲", "ReplayUnavailable"], ["第三讲", "HIDDEN"]])
        data = exam_clues.scan(self.root)
        self.assertNotIn("HIDDEN", json.dumps(data))
        by_key = {entry["lesson"]: entry for entry in data["lessons"]}
        self.assertEqual(by_key["第一讲"]["hits"][0]["start"], 1.24)
        self.assertEqual(by_key["第一讲"]["source"], "official")
        self.assertIn("回放暂不可用", by_key["第二讲"]["issues"])
        self.assertEqual(by_key["第三讲"]["lines"], 0)

    def test_unusable_times_are_not_fabricated(self):
        for start in [None, True, -2, "00:02", 5]:
            write(self.d / "segments.json", [row(start, 5, "考试")])
            write(self.d / "official.json", [{"res": "考试"}])
            data = self.lesson()
            self.assertEqual(data["hits"], [])
            self.assertIn("缺少可定位转写", data["issues"])
        write(self.d / "segments.json", [])
        self.assertEqual(self.lesson()["lines"], 0)

    def test_html_and_cli_treat_transcript_as_data(self):
        val = "期末 </script><b>这是一句字幕</b>"
        write(self.d / "segments.json", [dict(row(0, 2, val), private="HIDDEN")])
        res = self.run_cli()
        html = (self.root / "考点线索.html").read_text("utf-8")
        self.assertNotIn("HIDDEN", html)
        self.assertNotIn("</script><b>", html)
        self.assertNotIn("这是一句字幕".encode(), res.stdout)
        self.assertIn(val, (self.root / "考点线索.json").read_text("utf-8"))

    def test_symlinks_and_missing_course(self):
        with self.assertRaises(ValueError):
            exam_clues.scan(self.root / "absent")
        outside = self.root / "outside"
        outside.write_text("[]", "utf-8")
        try:
            (self.d / "segments.json").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ValueError):
            self.lesson()

    def test_options(self):
        for args in [{"context": -1}, {"context": 301}, {"only": True}, {"terms": [" "]}]:
            with self.assertRaises(ValueError):
                self.lesson(**args)
