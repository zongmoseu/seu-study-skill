"""Launch an authorized cloud classroom lookup, one lesson or the entire term."""

import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

from media import atomic_output, course_path, ffmpeg_exe, folder_name, read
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
            "有 AI 内容标记，字幕以接口为准" if x.get("hasAiContent") else "",
        )
    choice = input("输入" + desc + "序号，回车选择第一个，输入 q 退出 ").strip() or "1"
    if choice.casefold() == "q":
        print("已取消选择")
        raise SystemExit(0)
    if not choice.isdecimal() or not 1 <= int(choice) <= len(items):
        raise ValueError("请选择列表中的有效序号")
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
    with (
        atomic_output(archive) as tmp,
        zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zipout,
    ):
        zipout.write(meta, "course.json")
        for name in names:
            path = d / name
            if path.is_file() and not path.is_symlink():
                zipout.write(path, path.relative_to(root))
    return archive


def sample():
    parser = argparse.ArgumentParser(description="直接从东大云课堂获取授权回放，默认交互选择一节")
    parser.add_argument("course", nargs="?", help="课程全名，可在运行时输入")
    parser.add_argument("teacher", nargs="?", help="教师姓名，可在运行时输入")
    parser.add_argument("--term", default="current", help="默认使用当前学期")
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--doctor", action="store_true", help="检查云课堂网络与浏览器，不读取登录态"
    )
    parser.add_argument("--root", type=Path, help="指定独立的课程输出目录")
    action.add_argument("--teachers", action="store_true", help="只列出同名课程教师与教学班")
    action.add_argument("--list", action="store_true", help="只列出云课堂课次，不下载")
    action.add_argument(
        "--semester", action="store_true", help="获取选定学期全部已发布课次，重跑可续传"
    )
    parser.add_argument("--class-id", help="指定教学班编号")
    parser.add_argument("--campus-interface", help="macOS 可指定连接校园网的网卡，如 en0")
    parser.add_argument(
        "--stream-audio", action="store_true", help="分段提取录音，不保存临时视频或匹配录屏"
    )
    args = parser.parse_args()
    from campus_network import campus_network

    if args.doctor:
        from connection import diagnose

        with campus_network(args.campus_interface) as config:
            return diagnose(config)
    course = (args.course or input("课程全名 ")).strip()
    if args.teachers:
        if not course or args.teacher or args.class_id:
            raise ValueError("--teachers 只需课程全名，不指定教师或教学班")
        with campus_network(args.campus_interface):
            return list_teachers(course, args.term)
    teacher = (args.teacher or input("授课教师 ")).strip()
    if not course or not teacher:
        raise ValueError("课程全名和授课教师不能为空")
    from campus import fetch

    with campus_network(args.campus_interface):
        if args.list or args.semester:
            args.course, args.teacher = course, teacher
            args.login, args.retry, args.date, args.model = True, False, None, "small"
            root = fetch(args, args.root)
            if root is not None:
                if not any((root / "lessons").glob("*/blocks.json")):
                    raise ValueError("暂无已完成的课次，请核对回放状态和 failures.json 后重试")
                build(root)
                print("学期总览", root / "overview.html")
            return
        single_lesson(course, teacher, args)


def list_teachers(course, term):
    """Read the exact course roster only. No lesson, subtitle or playback requests."""
    from campus import service
    from connection import retry_read

    srv = service(True)
    with srv._http() as client:
        rows, info = retry_read(srv._search, client, course, term)
    if not info["found"]:
        raise ValueError("学期未确定，请用 --term 指定学期")
    classes = {}
    for item in rows:
        if item["title"].strip().casefold() == course.casefold():
            teachers = classes.setdefault(str(item["teclId"]), [])
            for name in re.split(r"[,，、]", item["teacher"] or ""):
                if name.strip() and name.strip() not in teachers:
                    teachers.append(name.strip())
    if not classes:
        raise ValueError("没有同名课程，请核对课程全名和学期")
    print(info["selectedSemester"], course, len(classes), "个教学班，录音可用性待核实")
    for key, names in classes.items():
        print("、".join(names) or "教师待核", "--class-id", key)


def single_lesson(course, teacher, args):
    from campus import bind_collection, capture, lesson_key, service
    from connection import retry_read

    ffmpeg_exe()
    srv = service(True)
    with srv._http() as client:
        rows, info = retry_read(srv._search, client, course, args.term)
        if not info["found"]:
            raise ValueError("未确认学期，请用 --term 指定学期。")
        matches = srv._exact_course_matches(rows, course, teacher)
        if args.class_id:
            matches = [x for x in matches if str(x["teclId"]) == args.class_id]
        if not matches:
            print("平台返回的候选课程")
            for x in rows[:20]:
                print(x["title"], x["teacher"], x["semester"])
            raise ValueError("未精确匹配课程和教师，请核对全名与学期。")
        chosen = pick(matches, "教学班")
        print(info["selectedSemester"], chosen["title"], chosen["teacher"])
        lessons = retry_read(srv._lessons, client, chosen)
        # Prefer lessons with an official transcript, newest first within each group.
        lessons.sort(key=lambda x: (x["hasAiContent"], x["date"], x["time"]), reverse=True)
        item = pick(lessons, "课次")
        key = lesson_key(item)
        root = args.root or course_path(
            Path(__file__).resolve().parents[1], "data", folder_name(course, teacher), key
        )
        d = course_path(root, "lessons", key)
        meta = {
            "course": course,
            "teacher": teacher,
            "term": info["selectedSemester"],
            "classId": str(chosen["teclId"]),
        }
        bind_collection(root, meta, single_key=key)
        print("只测试以下课次", item["date"], item["time"], flush=True)
        if not course_path(d, "blocks.json").exists():
            for msg in capture(client, item, d, "small", stream_audio=args.stream_audio):
                print(msg)
    build(root)
    blocks = read(d / "blocks.json")
    print(
        "共",
        len(blocks),
        "个片段，含课件或画面图片",
        sum(bool(x.get("image")) for x in blocks),
        "段",
    )
    if any(x.get("referenceOnly") for x in blocks):
        print("平台目录仅用于时间定位，未包含课件图像。")
    if (d / "restricted").exists():
        print("平台未授权课件导出。")
    print("本地保存完成。单节原始资料包位于")
    print(package(root, d))


if __name__ == "__main__":
    from media import utf8_console

    utf8_console()
    os.umask(0o077)
    try:
        sample()
    except KeyboardInterrupt:
        sys.exit("已取消。")
    except Exception as e:  # noqa: BLE001 - keep signed URLs out of the CLI
        if isinstance(e, PermissionError):
            sys.exit("请关闭占用文件的程序，并确认课程目录可写。")
        if "connection" in sys.modules:
            from connection import error_hint

            if hint := error_hint(e):
                sys.exit(hint)
        print(
            str(e)
            if type(e) is ValueError or type(e).__name__ in ("ReplayUnavailable", "MediaDenied")
            else type(e).__name__ + "，请检查网络、浏览器登录和依赖安装。"
        )
        sys.exit(1)
