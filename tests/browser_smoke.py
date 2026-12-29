"""Opt-in end-to-end test. Run after building the synthetic example."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

DEMO = Path(__file__).resolve().parents[1] / "示例课程"


def check_reader(page, filename, *, packed):
    page.goto(filename.as_uri())
    page.locator("#cards article").first.wait_for()
    assert page.locator("#cards article").count() == 4
    assert page.locator("#home").count() == (0 if packed else 1)
    assert page.locator("nav button").count() == 7
    page.locator("#q").fill("卷积")
    assert page.locator("#cards article").count() == 3
    page.locator("#q").fill("卷积变换不存在")
    assert "没有相符" in page.locator("#cards").inner_text()
    page.locator("#q").fill("")
    for mode in range(7):
        page.locator(f'[data-mode="{mode}"]').click()
        text = page.locator("#cards").inner_text()
        assert text.strip()
        if mode == 3:
            diagram = page.locator("#cards img[alt*='AI 自绘']").first
            diagram.scroll_into_view_if_needed()
            page.wait_for_function(
                "document.querySelector(\"#cards img[alt*='AI 自绘']\").naturalWidth > 0"
            )
        if mode == 4:
            assert "不考证明" in text and "可能要求判断" not in text
        if mode == 5:
            assert "AI 推测" in text
    page.locator('[data-mode="0"]').click()
    page.locator("#toc>summary").click()
    page.locator('[data-open="1"]').click()
    assert page.locator("#cards article").count() == 2
    page.locator("#cards img").first.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('#cards img').naturalWidth > 0")
    page.locator("#qa>summary").click()
    assert page.locator("#qa article").count() == 2
    page.locator("#qa article").first.locator("button.play").last.click()
    page.wait_for_function(
        "document.querySelector('audio').currentTime >= 20 && !document.querySelector('audio').paused"
    )
    page.locator("#qa article").last.locator("button.play").first.click()
    page.wait_for_function(
        "document.querySelector('audio').dataset.lesson === '第02讲' && document.querySelector('audio').currentTime >= 6 && !document.querySelector('audio').paused"
    )
    page.locator("#qa article").first.locator("a").first.click()
    page.wait_for_function("document.querySelector('#lesson').value === '第01讲'")
    assert page.locator("article[aria-current]").count() == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check_exam_clues(page, root):
    page.goto((root / "考点线索.html").as_uri())
    assert page.locator("article").count() == 3
    page.locator("#q").fill("不考")
    assert page.locator("article").count() == 1
    assert "大家要会用" in page.locator("article .focus").inner_text()
    page.get_by_text("听命中行", exact=True).click()
    page.wait_for_function(
        "()=>{let a=document.querySelector('audio');return a.currentTime>=26.86 && !a.paused && a.readyState>=2}"
    )
    page.get_by_text("从前文听", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime < 3")
    page.locator("#close").click()
    page.locator("#q").fill("")
    page.select_option("#lesson", label="第01讲 (1)")
    page.get_by_text("听命中行", exact=True).click()
    page.wait_for_function(
        "()=>{let a=document.querySelector('audio');return decodeURIComponent(a.src).includes('第01讲') && a.currentTime>=27.6 && !a.paused && a.readyState>=2}"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check_exam_outputs(page, root):
    page.goto((root / "考试原话与录音定位.html").as_uri())
    page.locator("#search").fill("不考证明")
    assert page.locator("article:visible").count() == 1
    page.locator("article:visible [data-seek]").click()
    page.wait_for_function(
        "()=>{let a=document.querySelector('audio');return a.currentTime>=26.86 && !a.paused && a.readyState>=2}"
    )
    page.locator("#close").click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_text("打开考点复习文档", exact=True).click()
    page.locator("article").first.wait_for()
    assert page.locator("article").count() == 3
    sketch = page.locator(".worked img")
    if sketch.count():
        page.get_by_text("对照课件与解法", exact=True).first.click()
        sketch.focus()
        page.keyboard.press("Enter")
        page.locator("dialog[open]").wait_for()
        assert page.locator("#canvas img").get_attribute("src") == sketch.get_attribute("src")
        page.locator("#zoom").click()
        assert page.locator("#canvas.large").count() == 1
        page.keyboard.press("Escape")
        page.locator("dialog").wait_for(state="hidden")
    page.get_by_text("核对自测答案", exact=True).first.click()
    answer = page.get_by_text("末项为 4×1/4", exact=False)
    assert answer.is_visible()
    page.get_by_text("闭卷自测", exact=True).click()
    assert not answer.is_visible()
    assert not page.locator("article [data-seek]").first.is_visible()
    assert not page.locator(".worked img:visible").count()
    assert page.get_by_text("把第二个序列改成", exact=False).is_visible()
    page.locator("#search").fill("卷积核")
    assert page.locator("article:visible").count() == 1
    assert page.locator(".contents a:visible").count() == 0
    page.locator("#search").fill("")
    page.get_by_text("显示课堂提示和解法", exact=True).click()
    assert not answer.is_visible()
    page.locator("#search").fill("卷积核")
    assert page.locator(".contents a:visible").count() == 1
    page.locator("#search").fill("")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_text("课堂依据", exact=True).first.click()
    assert "别漏掉最后一项" in page.locator("article:target").inner_text()


def run(channel):
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        # There are deliberately no adjacent media files beside the standalone copy.
        single = Path(tmp).resolve() / "demo.html"
        shutil.copyfile(DEMO / "独立阅读版.html", single)
        course = Path(tmp).resolve() / "local"
        shutil.copytree(DEMO / "lessons", course / "lessons")
        shutil.copytree(DEMO / "notes", course / "notes")
        fixtures = DEMO / "考点演示"
        shutil.copyfile(fixtures / "模拟核对.json", course / "考点核对.json")
        shutil.copyfile(fixtures / "模拟编排.json", course / "复习编排.json")
        try:
            from PIL import Image
        except ImportError:
            flags = ["-S"]
        else:
            flags = []
            figures = course / "解题配图"
            figures.mkdir()
            Image.new("RGB", (620, 160), "teal").save(figures / "test.png")
            config = course / "复习编排.json"
            cards = json.loads(config.read_text("utf-8"))
            cards[0]["solutionFigure"] = {"file": "test.png", "alt": "自编题示意"}
            config.write_text(json.dumps(cards, ensure_ascii=False), "utf-8")
        subprocess.run(
            [
                sys.executable,
                *flags,
                str(DEMO.parent / "scripts/study.py"),
                "--root",
                str(course),
                "exam-clues",
                "--slides",
                str(fixtures / "模拟课件.md"),
                "--papers",
                str(fixtures / "模拟试题.md"),
            ],
            check=True,
        )
        browser = playwright.chromium.launch(channel=channel, headless=True, args=["--mute-audio"])
        try:
            for width in (1280, 375):
                page = browser.new_page(viewport={"width": width, "height": 820}, offline=True)
                page.set_default_timeout(8000)
                errors = []
                page.on("pageerror", lambda x, log=errors: log.append(str(x)))
                page.on(
                    "request",
                    lambda x, log=errors: (
                        log.append("network request")
                        if x.url.startswith(("http:", "https:"))
                        else None
                    ),
                )
                page.goto((DEMO / "overview.html").as_uri())
                assert page.locator(".qa details").count() == 2
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator(".grid section").first.locator("a").last.click()
                page.locator("article[aria-current]").wait_for()
                check_reader(page, DEMO / "index.html", packed=False)
                check_reader(page, single, packed=True)
                check_exam_clues(page, course)
                check_exam_outputs(page, course)
                assert not errors, errors
                page.close()
                print(
                    f"通过 {width}px · 总览、搜索、七个视图、配图、问答、跨讲回听、考点线索、原话与复习文档、离线单文件"
                )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", help="例如 chrome。需要浏览器支持 AAC 音频。")
    run(parser.parse_args().channel)
