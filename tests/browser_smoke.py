"""Opt-in end-to-end test. Run after building the synthetic example."""

import argparse
import shutil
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


def run(channel):
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        # There are deliberately no adjacent media files beside the standalone copy.
        single = Path(tmp).resolve() / "demo.html"
        shutil.copyfile(DEMO / "独立阅读版.html", single)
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
                assert not errors, errors
                page.close()
                print(f"通过 {width}px · 总览、搜索、七个视图、配图、问答、跨讲回听、离线单文件")
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", help="例如 chrome。需要浏览器支持 AAC 音频。")
    run(parser.parse_args().channel)
