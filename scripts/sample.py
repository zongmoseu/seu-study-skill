"""Run a single authorized class sample. No automatically uploaded files."""

import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

from media import course_path, ffmpeg_exe, read, write
from study import build


def pick(items, desc):
    if not items:
        raise ValueError("未找到" + desc)
    if len(items) == 1:
        return items[0]
    for i, x in enumerate(items, 1):
        print(
            i,
            x.get("date", ""),
            x.get("time", ""),
            x.get("title", ""),
            x.get("teacher", ""),
            x.get("teclId", ""),
        )
    choice = input("输入" + desc + "序号，回车选择第一个，输入 q 退出 ").strip() or "1"
    if not choice.isdigit() or not 1 <= int(choice) <= len(items):
        raise ValueError("已取消选择")
    return items[int(choice) - 1]


def package(root, d):
    # Only the selected session's lesson resources, never browser state or signed addresses.
    archive = course_path(root, "单节课堂资料.zip")
    if d != course_path(root, "lessons", d.name):
        raise ValueError("请核对课次目录")
    meta = course_path(root, "course.json")
    names = [
        "audio.m4a",
        "slides.pdf",
        "segments.json",
        "pages.json",
        "blocks.json",
        "markers.json",
        "转写.txt",
    ]
    names.extend(p.name for p in d.glob("*.jpg") if re.fullmatch(r"(p|frame)\d+\.jpg", p.name))
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zipout:
        zipout.write(meta, "course.json")
        for name in names:
            path = d / name
            if path.is_file() and not path.is_symlink():
                zipout.write(path, path.relative_to(root))
    return archive


def folder_name(course, teacher):
    name = re.sub(r"[^\w-]+", "_", course + "-" + teacher).strip("_-")[:75]
    if not name:
        raise ValueError("课程和教师姓名请至少包含一个文字或数字")
    return name


def sample():
    parser = argparse.ArgumentParser(description="通过学校认证页面选择一个已获授权的课次")
    parser.add_argument("course", nargs="?", help="课程全名，可在运行时输入")
    parser.add_argument("teacher", nargs="?", help="教师姓名，可在运行时输入")
    parser.add_argument("--term", default="current", help="默认使用当前学期")
    args = parser.parse_args()
    course = (args.course or input("课程全名 ")).strip()
    teacher = (args.teacher or input("授课教师 ")).strip()
    if not course or not teacher:
        raise ValueError("课程全名和授课教师不能为空")
    from campus import capture, lesson_key, service

    ffmpeg_exe()
    srv = service(True)
    with srv._http() as client:
        rows, info = srv._search(client, course, args.term)
        if not info["found"]:
            raise ValueError("未确认学期，请用 --term 指定学期。")
        matches = srv._exact_course_matches(rows, course, teacher)
        if not matches:
            print("平台返回的候选课程")
            for x in rows[:20]:
                print(x["title"], x["teacher"], x["semester"])
            raise ValueError("未精确匹配课程和教师，请核对全名与学期。")
        chosen = pick(matches, "教学班")
        print(info["selectedSemester"], chosen["title"], chosen["teacher"])
        lessons = srv._lessons(client, chosen)
        # Prefer lessons with an official transcript, newest first within each group.
        lessons.sort(key=lambda x: (x["hasAiContent"], x["date"], x["time"]), reverse=True)
        item = pick(lessons, "课次")
        key = lesson_key(item)
        root = course_path(
            Path(__file__).resolve().parents[1], "data", folder_name(course, teacher), key
        )
        d = course_path(root, "lessons", key)
        meta = {"course": course, "teacher": teacher, "term": info["selectedSemester"]}
        if read(course_path(root, "course.json"), meta) != meta:
            raise ValueError("目录已属于其他课程")
        write(root / "course.json", meta)
        print("只测试以下课次", item["date"], item["time"], flush=True)
        if not (d / "blocks.json").exists():
            for msg in capture(client, item, d, "small"):
                print(msg)
    build(root)
    blocks = read(d / "blocks.json")
    print("已定位片段数", sum(x.get("page") is not None for x in blocks), "/", len(blocks))
    if any(x.get("referenceOnly") for x in blocks):
        print("平台目录仅用于时间定位，未包含课件图像。")
    print("本地保存完成。单节原始资料包位于")
    print(package(root, d))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sample()
    except KeyboardInterrupt:
        sys.exit("已取消。")
    except Exception as e:  # noqa: BLE001 - keep signed URLs out of the CLI
        print(
            str(e)
            if type(e) is ValueError
            else type(e).__name__ + "，请检查网络、浏览器登录和依赖安装。"
        )
        sys.exit(1)
