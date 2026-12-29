"""Offline acceptance tests for the two exam products. Use synthetic data only."""

import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[1]
DEMO = BASE / "示例课程"
FIXTURES = DEMO / "考点演示"
sys.path.insert(0, str(BASE / "scripts"))
import exam_materials
from exam_materials import extract, inputs, parts
from exam_outputs import QUOTES, REVIEW
from media import write


class ExamOutputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "course"
        self.d = self.root / "lessons" / "第01讲"
        self.d.mkdir(parents=True)
        self.row = dict(start=8.75, end=10.25, text="本次不考证明，计算要会做。")
        write(self.d / "segments.json", [self.row])
        (self.d / "audio.m4a").write_bytes(b"local")
        write(self.root / "course.json", {"teacher": "示例教师", "classId": "hidden-identifier"})
        self.check = dict(
            lesson="第01讲",
            start=8.75,
            quote="不考证明，计算要会做。",
            cueTime=9.2,
            topic="输出长度",
            kind="要求与限制",
            status="已回听",
        )
        self.card = dict(
            topic="输出长度",
            slide="长度公式",
            paper="求输出长度",
            method="相加后减一",
            pitfall="检查端点",
            exercise="改为两个单点",
            solution="只有一项",
            source={k: self.check[k] for k in ("lesson", "start", "quote")},
        )
        self.checks = self.root / "考点核对.json"
        self.plan = self.root / "复习编排.json"
        self.quotes = self.root / QUOTES
        self.review = self.root / REVIEW
        self.slide = self.root / "用户提供" / "课件" / "概念.md"
        self.paper = self.root / "用户提供" / "真题" / "某卷.txt"
        for f in (self.slide, self.paper):
            f.parent.mkdir(parents=True)

    def provide(self):
        self.slide.write_text("# 输出长度\n长度公式 L=N+M−1。", "utf-8")
        self.paper.write_text("第 1 题 求输出长度。", "utf-8")

    def cli(self, *args, site=False):
        cmd = [sys.executable, "-B"] + ([] if site else ["-S"])
        r = subprocess.run(
            cmd
            + [
                str(BASE / "scripts/study.py"),
                "--root",
                str(self.root),
                "exam-clues",
                *map(str, args),
            ],
            capture_output=True,
            check=True,
        )
        self.assertTrue(self.quotes.is_file())
        self.assertNotIn(self.row["text"].encode(), r.stdout + r.stderr)
        return self.quotes.read_text("utf-8")

    def guide(self):
        self.provide()
        write(self.checks, [self.check])
        write(self.plan, [self.card])

    def test_missing_either_short_circuits_before_extraction(self):
        args = SimpleNamespace(quotes_only=False, slides=None, papers=None)
        for include in (None, self.paper, self.slide):
            self.provide()
            for p in (self.paper, self.slide):
                if p != include:
                    p.unlink()
            with patch.object(
                exam_materials, "extract", side_effect=AssertionError("read too early")
            ):
                a, b, info = inputs(self.root, args)
                self.assertFalse(a or b)
                self.assertIn("缺少", info)
            self.plan.write_text("not valid", "utf-8")
            html = self.cli()
            self.assertIn("本次不考证明", html)
            self.assertNotIn("已回听的教师原话", html)
            self.assertIn("缺少", html)
            self.assertFalse(self.review.exists())

    def test_quotes_only_ignores_explicit_and_default_materials_and_old_plan(self):
        self.guide()
        args = SimpleNamespace(quotes_only=True)
        with patch.object(exam_materials, "supplied", side_effect=AssertionError):
            self.assertIn("仅整理", inputs(self.root, args)[2])
        html = self.cli("--slides", self.slide, "--papers", self.paper, "--quotes-only")
        self.assertIn('data-seek="9.2"', html)
        self.assertNotIn("复习编排", html)
        self.assertFalse(self.review.exists())

    def test_generated_materials_and_cloud_downloads_not_accepted(self):
        self.provide()
        downloaded = self.d / "slides.pdf"
        downloaded.write_bytes(b"placeholder")
        generated = self.root / "自学教材.md"
        generated.write_text("勿当讲义", "utf-8")
        for path in (downloaded, generated):
            self.assertIn("缺少用户提供的可用课件", self.cli("--slides", path))
            self.assertFalse(self.review.exists())

    def test_duplicates_blank_broken_and_different_content(self):
        self.provide()
        for value in (" ", " 。", self.slide.read_text("utf-8")):
            self.paper.write_text(value, "utf-8")
            self.assertIn("未读到独立", self.cli())
            self.assertFalse(self.review.exists())
        self.assertIn("未读到", self.cli("--papers", self.slide))
        broken = self.paper.with_suffix(".docx")
        broken.write_bytes(b"not a zip file")
        self.assertIn("未读到", self.cli("--papers", broken))
        self.provide()
        html = self.cli("--papers", self.paper, "--papers", broken)
        self.assertIn("略过 1 份", html)
        self.assertTrue(self.review.exists())

    def test_guided_review_uses_exact_sources_and_stable_anchor(self):
        self.guide()
        write(self.plan, dict(overview="先列已知量。", cards=[self.card]))
        html = self.cli()
        review = self.review.read_text("utf-8")
        for expected in (
            "概念.md",
            "某卷.txt",
            "先列已知量。",
            "只有一项",
            "检查端点",
            'data-seek="9.2"',
        ):
            self.assertIn(expected, review)
        anchor = re.search(r"录音定位.html#(q\w+)", review)[1]
        self.assertIn('id="' + anchor + '"', html)
        self.assertNotIn(str(self.root), review + html)
        self.assertNotIn("hidden-identifier", review + html)
        self.assertIn("示例教师", review + html)
        write(self.d / "segments.json", [dict(start=0, end=4, text="期末考试"), self.row])
        self.assertIn('id="' + anchor + '"', self.cli())
        self.assertNotIn("期末考试", self.review.read_text("utf-8"))

    def test_only_terms_does_not_inject_hand_checks(self):
        write(self.checks, [self.check])
        self.assertNotIn("输出长度", self.cli("--term", "不存在的关键词", "--only-terms"))
        self.assertIn("已回听的教师原话", self.cli("--term", "证明", "--only-terms"))
        write(self.checks, [dict(self.check, status="排除")])
        self.assertIn("未找到可列出的提示", self.cli())
        self.assertIn("本次不考", (self.root / "考点线索.json").read_text("utf-8"))

    def test_invalid_cues_and_stale_quotes_do_not_replace_transcript(self):
        for bad in (
            dict(cueTime=10.25),
            dict(cueTime=True),
            dict(quote="考整道大题"),
            dict(start=8),
            dict(status="自动推断"),
        ):
            write(self.checks, [self.check | bad])
            html = self.cli()
            self.assertIn("未采用", html)
            self.assertNotIn("已回听的教师原话", html)
            self.assertIn("自动命中", html)
            self.assertIn('data-seek="8.75"', html)
        (self.d / "audio.m4a").unlink()
        self.assertIn("缺本地录音", self.cli())

    def test_new_guidance_requires_real_excerpt_and_not_a_keyword_hit(self):
        self.guide()
        self.cli()
        previous = self.review.read_bytes()
        for bad in (
            dict(paper="别的题目"),
            dict(concept=[]),
            dict(solution=""),
            dict(source=self.card["source"] | dict(quote="本次")),
            dict(slideFile="错误.md"),
            dict(paperImages=["../a.png"]),
        ):
            write(self.plan, [self.card | bad])
            html = self.cli()
            self.assertIn("保留上次", html)
            self.assertNotIn("打开考点复习文档", html)
            self.assertEqual(self.review.read_bytes(), previous)
        self.checks.unlink()
        write(self.plan, [self.card])
        self.assertIn("未通过核对", self.cli())
        self.paper.unlink()
        self.assertIn("缺少", self.cli())
        self.assertEqual(previous, self.review.read_bytes())

    def test_disambiguation_is_scoped_to_supplied_files(self):
        self.guide()
        extra = self.slide.with_name("第二份.md")
        extra.write_text("另一页也有长度公式。", "utf-8")
        self.assertIn("未通过核对", self.cli())
        write(self.plan, [self.card | dict(slideFile=self.slide.name)])
        self.assertIn("打开考点复习文档", self.cli())

    def test_unsafe_text_is_escaped_and_context_not_copied(self):
        self.guide()
        x = "</script><img src=x onerror=alert(1)>"
        write(self.checks, [dict(self.check, note=x)])
        write(self.plan, [self.card | dict(method=x)])
        write(self.d / "segments.json", [self.row, dict(start=11, end=13, text="相邻行只用于核对")])
        for page in (self.cli(), self.review.read_text("utf-8")):
            self.assertNotIn(x, page)
            self.assertIn("&lt;img", page)
            self.assertNotIn("相邻行只用于核对", page)
            self.assertIn("default-src 'none'", page)

    def test_auto_match_not_teacher_instruction_or_solution(self):
        self.provide()
        self.cli()
        html = self.review.read_text("utf-8")
        self.assertIn("本地速查版", html)
        self.assertIn("未关联教师原话", html)
        self.assertNotIn("核对自测答案", html)
        self.assertNotIn("课堂依据", html)
        self.paper.write_text("冷门学科，另解。", "utf-8")
        self.cli()
        self.assertIn("未配对的试题", self.review.read_text("utf-8"))

    def test_check_malformed_metadata_and_manual_json(self):
        self.checks.write_text("{", "utf-8")
        (self.root / "course.json").write_text("{", "utf-8")
        self.assertIn("格式有误", self.cli())
        self.provide()
        self.plan.write_text("{", "utf-8")
        self.assertIn("未通过核对", self.cli())

    def test_symlinks_never_used_as_exam_material_or_overwritten(self):
        self.guide()
        copy = self.root / "backup.txt"
        self.paper.rename(copy)
        try:
            self.paper.symlink_to(copy)
        except OSError:
            self.skipTest("系统不支持无权限创建符号链接")
        self.assertIn("缺少", self.cli())
        self.assertFalse(self.review.exists())
        self.paper.unlink()
        self.provide()
        self.review.symlink_to(copy)
        old = copy.read_bytes()
        self.assertIn("保存失败", self.cli())
        self.assertEqual(old, copy.read_bytes())

    def test_numbering_and_decimal_frequencies(self):
        self.assertEqual(
            list(parts("1. 计算\n3.25 单位\n2．证明\n（1）列式")),
            ["1. 计算\n3.25 单位", "2．证明\n（1）列式"],
        )

    def test_office_run_join_and_presentation_order(self):
        slide = self.slide.with_suffix(".pptx")
        paper = self.paper.with_suffix(".docx")
        with ZipFile(slide, "w") as z:
            z.writestr(
                "ppt/presentation.xml",
                '<p xmlns:r="urn:r"><sldIdLst><sldId r:id="b"/><sldId r:id="a"/></sldIdLst></p>',
            )
            z.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<rels><rel Id="a" Target="slides/slide1.xml"/><rel Id="b" Target="slides/slide3.xml"/></rels>',
            )
            for i in [1, 3]:
                z.writestr(f"ppt/slides/slide{i}.xml", f"<s><p><t>幻灯片{i}</t></p></s>")
        with ZipFile(paper, "w") as z:
            z.writestr("word/document.xml", "<body><p><t>求输出</t><t>长度</t></p></body>")
        a, b = extract([slide, paper], set())
        self.assertEqual(b, 0)
        self.assertEqual([p.text for p in a], ["幻灯片3", "幻灯片1", "求输出长度"])
        self.assertIn("第 1 页", a[0].location)

    def test_optional_picture_comes_only_from_matched_local_document(self):
        try:
            import pypdfium2
            from PIL import Image
        except ImportError:
            self.skipTest("可选的本地 PDF 与插图依赖未安装")
        self.assertTrue(pypdfium2)
        slide = self.slide.with_suffix(".pdf")
        shutil.copyfile(DEMO / "lessons/第01讲/slides.pdf", slide)
        texts, _ = extract([slide], set())
        self.assertTrue(texts)
        img = io.BytesIO()
        Image.new("RGB", (6, 4), "navy").save(img, "PNG")
        with ZipFile(self.paper.with_suffix(".docx"), "w") as z:
            z.writestr("word/document.xml", "<body><p><t>求输出长度</t></p></body>")
            z.writestr("word/media/test.png", img.getvalue())
        write(self.checks, [self.check])
        write(
            self.plan,
            [dict(self.card, slide=texts[0].text, paperImages=["test.png"], slidePage=True)],
        )
        self.assertIn("打开考点复习文档", self.cli(site=True))
        self.assertEqual(self.review.read_text("utf-8").count("data:image/png;base64,"), 2)
        old = self.review.read_bytes()
        for names in (["test.png", "test.png"], ["missing.png"], ["../test.png"], [123]):
            write(self.plan, [dict(self.card, slide=texts[0].text, paperImages=names)])
            self.assertIn("未通过核对", self.cli(site=True))
            self.assertEqual(self.review.read_bytes(), old)

    def test_solution_sketch_is_optional_local_and_separate_from_evidence(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("未安装可选插图依赖")
        self.guide()
        folder = self.root / "解题配图"
        folder.mkdir()
        image = folder / "solution-01.png"
        Image.new("RGB", (100, 20), "navy").save(image)
        sketch = {"file": image.name, "alt": "两项求和 < 10"}
        write(self.plan, [dict(self.card, solutionFigure=sketch)])
        html = self.cli(site=True)
        self.assertNotIn("两项求和", html)
        orig = self.review.read_text("utf-8")
        question, answer = orig.split("<summary>对照课件与解法</summary>")
        self.assertNotIn("data:image/png", question)
        self.assertIn("两项求和 &lt; 10", answer)
        self.assertIn('class="worked"', answer.split("</details>")[0])
        self.assertNotIn(image.name, orig)
        for bad in (
            None,
            {},
            dict(sketch, file="../test.png"),
            dict(sketch, alt=""),
            dict(sketch, file="missing.png"),
        ):
            write(self.plan, [dict(self.card, solutionFigure=bad)])
            self.assertIn("未通过核对", self.cli(site=True))
            self.assertEqual(self.review.read_text("utf-8"), orig)
        self.paper.unlink()
        self.assertIn("缺少", self.cli(site=True))

    def test_solution_sketch_symlink_is_ignored(self):
        self.guide()
        outside = self.root / "手稿.png"
        outside.write_bytes(b"not a picture")
        folder = self.root / "解题配图"
        folder.mkdir()
        try:
            (folder / "solution.png").symlink_to(outside)
        except OSError:
            self.skipTest("系统不支持无权限创建符号链接")
        from exam_figures import worked_figure

        card = dict(self.card, solutionFigure=dict(file="solution.png", alt="A"))
        with self.assertRaisesRegex(ValueError, "符号链接"):
            worked_figure(self.root, card)

    def test_synthetic_course_end_to_end(self):
        shutil.rmtree(self.root)
        for folder in ("lessons", "notes"):
            shutil.copytree(DEMO / folder, self.root / folder)
        shutil.copyfile(FIXTURES / "模拟编排.json", self.plan)
        shutil.copyfile(FIXTURES / "模拟核对.json", self.checks)
        html = self.cli("--slides", FIXTURES / "模拟课件.md", "--papers", FIXTURES / "模拟试题.md")
        self.assertIn("26.86 秒", html)
        self.assertIn("手记摘录", html)
        self.assertEqual(self.review.read_text("utf-8").count("核对自测答案"), 3)


if __name__ == "__main__":
    unittest.main()
