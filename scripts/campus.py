"""Use the version-pinned SEUdaily course client with the user's authenticated session."""

import hashlib
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from campus_network import media_proxy
from connection import MediaDenied, retry_read
from media import (
    audio,
    checked_rows,
    course_path,
    folder_name,
    official,
    prepare,
    read,
    replace_file,
    write,
)


class ReplayUnavailable(ValueError):
    """A timetable entry exists, but the platform returned no playable stream."""


def service(login):
    from seudaily.service import CourseService

    cookie = Path.home() / ".seu-study" / "cookies.json"
    cookie.parent.mkdir(mode=0o700, exist_ok=True)
    os.environ.setdefault("SEUDAILY_BROWSER", "chromium")
    # Both CourseService and CampusSession read these on construction.
    # Empty canonical values also disable the client's legacy env fallback.
    os.environ["SEUDAILY_USERNAME"] = os.environ["SEUDAILY_PASSWORD"] = ""
    srv = CourseService(cookie_file=cookie)
    if login:
        print("如需登录，请在弹出的学校认证页面亲自完成。", flush=True)
        status = srv.authorize().get("status")
        if status == "permission_denied":
            raise ValueError("学校未授权此账号访问云课堂。")
        if status != "authorized":
            raise ValueError("学校登录未完成，请确认校园网络和认证状态。")
    return srv


def lesson_key(item):
    key = re.sub(
        "[^a-zA-Z0-9_-]", "", item["date"] + "-" + item["time"] + "-" + str(item["courseId"])
    )
    if not key.strip("-"):
        raise ValueError("课次编号无效")
    return key


def slide_markers(docs):
    """Keep only seek times and visible list positions, never image URLs or OCR."""
    marks = []
    for doc in docs:
        if doc.get("showFlag") is not True:
            continue
        t = doc.get("imageSeekTime")
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t < float("inf"):
            return []
        if marks and t <= marks[-1][0]:
            return []
        marks.append([t, len(marks) + 1])
    return marks


def check_media_url(url):
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise ValueError("无效的媒体地址") from None
    if (
        u.scheme != "https"
        or u.username is not None
        or port not in (None, 443)
        or "\\" in url
        or not (u.hostname or "").endswith(".seu.edu.cn")
    ):
        raise ValueError("媒体地址不在已支持的校园 HTTPS 域内")


@contextmanager
def recording(directory):
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".mp4", delete=False) as file:
        source = Path(file.name)
    try:
        yield source
    finally:
        source.unlink(missing_ok=True)


STRONG_ETAG = re.compile(r'"[a-zA-Z0-9._:-]{1,128}"')


def download(url, path):
    """Only append bytes from the same representation. Never persist the signed URL."""
    check_media_url(url)
    resource = urlsplit(url)
    key = hashlib.sha256((resource.hostname + resource.path).encode()).hexdigest()[:16]
    part = course_path(path.parent, key + ".part")
    state = course_path(path.parent, key + ".part.json")

    def transfer():
        saved = read(state, {})
        offset = part.stat().st_size if part.exists() else 0
        headers = {"Accept-Encoding": "identity"}
        if 0 < offset < saved.get("length", 0) and STRONG_ETAG.fullmatch(saved.get("etag", "")):
            headers.update({"Range": f"bytes={offset}-", "If-Range": saved["etag"]})
        with httpx.stream(
            "GET",
            url,
            headers=headers,
            timeout=90,
            follow_redirects=False,
            proxy=media_proxy.get(),
            trust_env=False,
        ) as response:
            status = response.status_code
            tag = response.headers.get("etag", "")
            if status == 206 and "Range" in headers:
                total = saved["length"]
                if (
                    response.headers.get("content-range") != f"bytes {offset}-{total - 1}/{total}"
                    or tag != saved["etag"]
                ):
                    state.unlink(missing_ok=True)
                    raise httpx.RemoteProtocolError("回放已变化，需重新读取")
                mode = "ab"
            elif status == 200:
                total = int(response.headers.get("content-length", "0"))
                state.unlink(missing_ok=True)
                mode = "wb"
            elif status in (401, 403):
                raise MediaDenied(f"媒体响应 {status}，请重新查询回放并核对授权。")
            elif status == 416 and "Range" in headers:
                state.unlink(missing_ok=True)
                raise httpx.RemoteProtocolError("回放范围变化，需重新读取")
            else:
                raise ValueError(f"媒体响应 {status}")
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError("媒体编码不支持续传")
            with part.open(mode) as file:
                if mode == "wb" and total and STRONG_ETAG.fullmatch(tag):
                    write(state, {"etag": tag, "length": total})
                for chunk in response.iter_bytes(256 * 1024):
                    file.write(chunk)
                    if total and file.tell() > total:
                        raise ValueError("回放超出预期长度")
                if not file.tell() or (total and file.tell() != total):
                    raise httpx.RemoteProtocolError("回放不完整")
        replace_file(part, path)
        state.unlink(missing_ok=True)

    try:
        retry_read(transfer)
    finally:
        if not state.exists():
            part.unlink(missing_ok=True)


def capture(client, item, d, model, *, stream_audio=False):
    from seudaily.campus_auth import CampusAuthError
    from seudaily.campus_endpoints import COURSE_ENDPOINTS
    from seudaily.course_http import CourseAPIError

    cid = item["courseId"]
    streams = [
        s for s in (retry_read(client.play, cid).get("courseVodViewList") or []) if s.get("url")
    ]
    if not streams and not (d / "audio.m4a").is_file():
        raise ReplayUnavailable("课次已列出，平台暂未提供回放。可在回放可用后重试。")
    d.mkdir(exist_ok=True, parents=True)

    def by_num(i):
        return next((s for s in streams if str(s.get("viewNum")) == str(i)), None)

    warning = []
    if not (d / "segments.json").exists():
        try:
            payload = retry_read(client.subtitle, cid).get("data") or {}
            rows = payload.get("afterAssemblyList") or payload.get("beforeAssemblyList") or []
            if rows:
                clean = [
                    {
                        k: r[k]
                        for k in ("res", "zh", "timeRanges", "time", "bg", "ed", "start", "end")
                        if k in r
                    }
                    for r in rows
                ]
                write(d / "official.json", clean)
        except (CampusAuthError, httpx.TransportError):
            raise
        except (CourseAPIError, httpx.HTTPError, TypeError, KeyError, ValueError):
            warning.append("平台字幕不可用")
    screen_allowed = True
    pdf = course_path(d, "slides.pdf")
    if not pdf.exists() and not (d / "restricted").exists():
        docs = []
        try:
            docs = (
                retry_read(client.get, COURSE_ENDPOINTS["slides"], {"courseId": cid}).get("data")
                or {}
            ).get("docList") or []
            if docs:
                with tempfile.TemporaryDirectory(dir=d) as folder:
                    candidate = Path(folder) / "slides.pdf"
                    retry_read(client.save_slides, cid, candidate)
                    replace_file(candidate, pdf)
                write(d / "ocr.json", [str(doc.get("ocrText") or "") for doc in docs])
        except (CampusAuthError, httpx.TransportError):
            raise
        except (CourseAPIError, httpx.HTTPError, TypeError, KeyError, ValueError) as e:
            # A rejected export is not a reason to reproduce the denied document.
            if (
                getattr(e, "forbidden", False)
                or getattr(getattr(e, "response", None), "status_code", None) == 403
            ):
                (d / "restricted").touch()
                marks = slide_markers(docs)
                if marks:
                    write(d / "markers.json", marks)
                warning.append("平台未授权课件导出，不保存课件或截帧")
            else:
                screen_allowed = False
                warning.append("课件导出失败，仅保留音频和字幕，不截帧")
    with recording(d) as source:
        if not (d / "audio.m4a").exists():
            for view in sorted(
                streams, key=lambda x: {"5": 0, "3": 1, "1": 3}.get(str(x.get("viewNum")), 2)
            ):
                try:
                    if stream_audio:
                        from stream_audio import extract

                        check_media_url(view["url"])
                        extract(view["url"], d, media_proxy.get())
                    else:
                        download(view["url"], source)
                        audio(source, d)
                    break
                except (MediaDenied, httpx.TransportError):
                    raise
                except (httpx.HTTPError, ValueError, subprocess.CalledProcessError):
                    continue
            else:
                raise ValueError("没有可下载的音轨")
        duration = audio(d / "audio.m4a", d)
        rows = official(read(d / "official.json", []))
        if rows and not (d / "segments.json").exists():
            try:
                write(d / "segments.json", checked_rows(rows, duration))
            except ValueError:
                warning.append("字幕时间异常，改用本地转写")
        screen = by_num(1)
        video = None
        pending_screen = course_path(d, "screen.pending")
        if pending_screen.exists() and not stream_audio and not (d / "restricted").exists():
            if not screen or not screen_allowed:
                raise MediaDenied("上次未完成的屏幕流仍不可用，已保留音频。")
        if screen and not stream_audio and screen_allowed and not (d / "restricted").exists():
            try:
                download(screen["url"], source)
                video = source
            except (MediaDenied, httpx.TransportError):
                pending_screen.touch()
                raise
            except (httpx.HTTPError, ValueError):
                if pending_screen.exists():
                    raise
                warning.append("未取得屏幕流")
        if not pdf.exists() and not video and not (d / "markers.json").exists():
            warning.append("无课件")
        prepare(d, video=video, model=model)
        pending_screen.unlink(missing_ok=True)
    return warning


def term_root(meta):
    base = course_path(Path("data"), folder_name(meta["course"], meta["teacher"]))
    # Older collections used the semester name alone. Only resume an exact class match.
    if re.fullmatch(r"[\w-]+", meta["term"]):
        previous = course_path(base, meta["term"])
        saved = read(course_path(previous, "course.json"), {})
        if all(saved.get(k) == v for k, v in meta.items()):
            return previous
    return course_path(base, folder_name(meta["term"], meta["classId"]))


def bind_collection(root, meta, *, single_key=None):
    """Bind the output mode before capture, even when the first download fails."""
    path = course_path(root, "course.json")
    saved = read(path, meta)
    mode = "single" if single_key else "semester"
    lessons = course_path(root, "lessons")
    existing = {d.name for d in lessons.glob("*") if d.is_dir()}
    # Legacy semester runs wrote a ledger even for one date. An unmarked
    # lone lesson may be an interrupted single capture with no ZIP yet.
    ledger = course_path(root, "failures.json").exists()
    archive = course_path(root, "单节课堂资料.zip").exists()
    previous = saved.get("collectionMode")
    if previous is None:
        if ledger or len(existing) > 1:
            previous = "semester"
        elif archive or existing:
            previous = "single"
    if (previous and previous != mode) or (single_key and ledger) or (not single_key and archive):
        raise ValueError("单节和学期目录须分开，请另选 --root")
    if single_key and (
        saved.get("singleLesson", single_key) != single_key or existing - {single_key}
    ):
        raise ValueError("单节目录只能保存同一课次，请另选 --root")
    for key, value in meta.items():
        # A legacy single lesson lacked a class ID. Require its exact lesson key.
        if key == "classId" and key not in saved and single_key and existing == {single_key}:
            continue
        if saved.get(key) != value:
            raise ValueError("目录已属于其他课程、班级或学期，请另选 --root")
    bound = {**saved, **meta, "collectionMode": mode}
    if single_key:
        bound["singleLesson"] = single_key
    write(path, bound)


def fetch(args, root=None):
    from seudaily.campus_auth import CampusAuthError

    srv = service(args.login)
    with srv._http() as client:
        found, info = retry_read(srv._search, client, args.course, args.term)
        if not info["found"]:
            raise ValueError("学期未确定，请用 --term 指定 " + str(info["availableSemesters"]))
        matches = srv._exact_course_matches(found, args.course, args.teacher)
        if args.class_id:
            matches = [x for x in matches if str(x["teclId"]) == args.class_id]
        if len(matches) != 1:
            for x in (matches or found)[:20]:
                print(x["title"], x["teacher"], x["semester"], "--class-id", x["teclId"])
            raise ValueError("没有唯一匹配的班级，请核对课程全名、老师和教学班")
        chosen = matches[0]
        lessons = sorted(
            retry_read(srv._lessons, client, chosen),
            key=lambda x: (x["date"], x["time"], x["sequence"]),
        )
        if not lessons:
            raise ValueError("该学期没有已发布课次")
        meta = {
            "course": args.course,
            "teacher": args.teacher,
            "term": info["selectedSemester"],
            "classId": str(chosen["teclId"]),
        }
        print(
            meta["term"],
            chosen["title"],
            chosen["teacher"],
            len(lessons),
            "个目录课次，回放以实际可用为准",
        )
        if args.list:
            for x in lessons:
                print(
                    x["date"],
                    x["time"],
                    x["title"],
                    "有 AI 内容标记" if x.get("hasAiContent") else "",
                )
            return
        if root is None:
            root = term_root(meta)
        chosen_lessons = [x for x in lessons if not args.date or x["date"] == args.date]
        if not chosen_lessons:
            raise ValueError("没有该日期的课")
        bind_collection(root, meta)
        log = course_path(root, "failures.json")
        failed = dict(read(log, []))
        pending = []
        for item in chosen_lessons:
            key = lesson_key(item)
            d = course_path(root, "lessons", key)
            if course_path(d, "blocks.json").exists():
                failed.pop(key, None)
                continue
            if args.retry and key not in failed:
                continue
            pending.append((key, item, d))
            failed.setdefault(key, "NotStarted")
        # Persist the selection before the first request so --retry also covers
        # untouched lessons after a transport failure or process interruption.
        write(log, sorted(failed.items()))
        for key, item, d in pending:
            print(item["date"], item["time"], flush=True)
            try:
                options = {"stream_audio": True} if getattr(args, "stream_audio", False) else {}
                print(
                    " ".join(capture(client, item, d, args.model, **options)) or "已处理",
                    flush=True,
                )
                failed.pop(key, None)
            except (ReplayUnavailable, MediaDenied) as e:
                failed[key] = type(e).__name__
                print(str(e), flush=True)
            except (CampusAuthError, httpx.TransportError) as e:
                failed[key] = type(e).__name__
                print("获取中断，未完成和未开始的课次已记录，恢复连接或认证后可重跑。", flush=True)
                raise
            except Exception as e:  # noqa: BLE001 - isolate failures and record only their type
                failed[key] = type(e).__name__
                print("本节未完成", type(e).__name__, flush=True)
            finally:
                write(log, sorted(failed.items()))
        if failed:
            print("有课次尚未获取，见 failures.json，重新运行可续传")
        return root
