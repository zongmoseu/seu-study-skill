"""Local media, page timing, and speech processing."""

import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path


def utf8_console():
    if os.name == "nt":
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")


def read(p, default=None):
    return json.loads(p.read_text("utf-8-sig")) if p.exists() else default


def replace_file(source, target):
    for attempt in range(4):
        try:
            source.replace(target)
            return
        except PermissionError as error:
            if attempt == 3:
                raise PermissionError("目标文件被占用或没有写入权限") from error
            time.sleep(0.1 * 2**attempt)


@contextmanager
def atomic_output(target):
    """Close before reopening on Windows. Commit only a completed output."""
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=target.suffix, delete=False) as f:
        temp = Path(f.name)
    try:
        yield temp
        replace_file(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def write(p, x):
    p.parent.mkdir(parents=True, exist_ok=True)
    with atomic_output(p) as temp:
        temp.write_text(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")


def folder_name(course, teacher):
    name = re.sub(r"[^\w-]+", "_", course + "-" + teacher).strip("_-")[:75]
    if not name:
        raise ValueError("课程和教师姓名请至少包含一个文字或数字")
    if os.name == "nt" and len(name) > 44:
        name = name[:35] + "-" + hashlib.sha256((course + "\0" + teacher).encode()).hexdigest()[:8]
    return name


def course_path(root, *parts):
    """Refuse symlinks or path traversal inside a course, including output folders."""
    path = root
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part or ":" in part:
            raise ValueError("无效的课程文件名")
        path = path / part
        if os.name == "nt":
            if (
                re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(\..*)?", part)
                or part.endswith((" ", "."))
                or any(c in part for c in '<>"|?*')
            ):
                raise ValueError("Windows 文件名无效，请更换课次或目录名")
            if len(str(path.absolute()).encode("utf-16-le")) // 2 >= 248:
                raise ValueError("课程路径过长，请移到较短的可写目录或用 --root 指定短路径。")
        if path.is_symlink() or (
            os.name == "nt"
            and path.exists()
            and getattr(path.lstat(), "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT
        ):
            raise ValueError("课程文件和子目录不能是符号链接")
    return path


def clock(t):
    m, s = divmod(int(t), 60)
    return f"{m:02}:{s:02}"


def quote_time(block, quote, cue=None):
    """An optional verified seek must lie in a row containing this exact quote."""
    rows = [r for r in block["rows"] if quote in r["text"]]
    if not quote.strip() or not rows:
        raise ValueError("找不到对应的逐字引文 " + block["id"])
    if cue is None:
        return rows[0]["start"]
    if type(cue) not in (int, float) or not any(r["start"] <= cue < r["end"] for r in rows):
        raise ValueError("回听秒数须在对应引文的字幕范围内 " + block["id"])
    return cue


def seconds(t):
    n = 0
    for d in str(t).replace(",", ".").split(":"):
        n = n * 60 + float(d)
    return n


def official(rows):
    result = []
    for x in rows:
        text = (x.get("res") or x.get("zh") or "").strip()
        if not text:
            continue
        try:
            if x.get("timeRanges"):
                a, b = x["timeRanges"][0]["start"], x["timeRanges"][-1]["end"]
            elif x.get("time"):
                a, b = x["time"].split("-", 1)
            elif x.get("bg") is not None:
                a, b = float(x["bg"]) / 1000, float(x["ed"]) / 1000
            else:
                a, b = x["start"], x["end"]
            a, b = seconds(a), seconds(b)
            if not 0 <= a < b or not math.isfinite(b):
                return []
            result.append({"start": a, "end": b, "text": text})
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            return []  # incomplete clock data requires full ASR, not invented timestamps
    return sorted(result, key=lambda x: x["start"])


def subtitles(p):
    if p.suffix.lower() == ".json":
        return read(p)
    out = []
    for block in re.split(r"\n\s*\n", p.read_text("utf-8-sig").strip()):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            if "-->" in line:
                a, b = line.split("-->")
                out.append(
                    {
                        "start": seconds(a.strip()),
                        "end": seconds(b.strip().split()[0]),
                        "text": " ".join(lines[i + 1 :]).strip(),
                    }
                )
                break
    if not out:
        raise ValueError("没有有效的 SRT/VTT 时间轴")
    return out


def run(args):
    return subprocess.run(args, capture_output=True, check=True).stdout


def ffmpeg_exe():
    """Also work when the virtualenv's Python is invoked without activation."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except (ImportError, RuntimeError) as error:
        raise ValueError(
            "未找到 ffmpeg，请安装 ffmpeg 或在虚拟环境安装 imageio-ffmpeg。"
        ) from error


def audio(source, d):
    p = d / "audio.m4a"
    if not p.exists():
        with atomic_output(p) as tmp:
            run(
                [
                    ffmpeg_exe(),
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(source),
                    "-map",
                    "0:a:0",
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "64k",
                    "-movflags",
                    "+faststart",
                    str(tmp),
                ]
            )
    if not shutil.which("ffprobe"):
        import av

        with av.open(str(p)) as track:
            return float(track.duration) / av.time_base
    return float(
        run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]
        )
    )


@lru_cache(maxsize=1)
def whisper(model):
    from faster_whisper import WhisperModel

    return WhisperModel(model, device="cpu", compute_type="int8")


def transcribe(d, model):
    import numpy as np

    pcm = run(
        [
            ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(d / "audio.m4a"),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ]
    )
    segments, _ = whisper(model).transcribe(
        np.frombuffer(pcm, dtype="<f4"),
        language="zh",
        vad_filter=True,
        condition_on_previous_text=False,
    )
    return [
        {"start": round(x.start, 2), "end": round(x.end, 2), "text": x.text.strip()}
        for x in segments
        if x.text.strip()
    ]


def render(d):
    pages = []
    if (d / "slides.pdf").exists():
        import pypdfium2 as pdf

        with closing(pdf.PdfDocument(str(d / "slides.pdf"))) as doc:
            for i in range(1, len(doc) + 1):
                name = f"p{i:03}.jpg"
                with closing(doc[i - 1]) as page:
                    with closing(page.get_textpage()) as textpage:
                        slide = textpage.get_text_bounded().replace("\r\n", "\n").strip()
                    with closing(page.render(scale=1200 / page.get_width())) as bitmap:
                        bitmap.to_pil().convert("RGB").save(course_path(d, name), quality=85)
                pages.append({"page": i, "image": name, "slide": slide})
    ocr = read(d / "ocr.json", [])
    if len(ocr) == len(pages):
        for page, text in zip(pages, ocr, strict=True):
            if not page["slide"]:
                page["slide"] = text
    return pages


def timeline(video, d, pages, step=2):
    """Match full-screen slides, including repeats. Unknown frames stay unmatched."""
    import cv2 as cv
    import numpy as np

    def feature(im):
        im = cv.resize(cv.cvtColor(im, cv.COLOR_BGR2GRAY), (128, 72), interpolation=cv.INTER_AREA)
        im = im.astype("float32").ravel()
        im -= im.mean()
        return im / max(0.001, np.linalg.norm(im))

    def load(p):
        return cv.imdecode(np.frombuffer((d / p["image"]).read_bytes(), np.uint8), cv.IMREAD_COLOR)

    refs = np.array([feature(load(p)) for p in pages]) if pages else None
    cap = cv.VideoCapture(str(video))
    if not cap.isOpened():
        raise ValueError("屏幕录像不可读")
    sec = 0
    events = []
    last = None
    try:
        while True:
            cap.set(cv.CAP_PROP_POS_MSEC, sec * 1000)
            ok, frame = cap.read()
            if not ok:
                break
            f = feature(frame)
            if refs is not None:
                scores = (refs * f).sum(axis=1)
                idx = int(scores.argmax())
                num = (
                    idx + 1
                    if scores[idx] >= 0.62
                    and (len(scores) == 1 or scores[idx] - np.partition(scores, -2)[-2] > 0.025)
                    else None
                )
            else:
                if last is None or np.dot(f, last) < 0.85:
                    num = len(pages) + 1
                    if num > 300:
                        raise ValueError("画面变化过多，请确认提供的是课件屏幕流")
                    name = f"frame{num:03}.jpg"
                    (d / name).write_bytes(cv.imencode(".jpg", frame)[1].tobytes())
                    pages.append({"page": num, "image": name, "slide": "", "keyframe": True})
                    last = f
                num = len(pages)
            if not events or events[-1][1] != num:
                events.append([sec, num])
            sec += step
    finally:
        cap.release()
    if events:
        events.append([sec, None])
    return events


def grams(text):
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", text.casefold())
    return {s[i : i + 2] for i in range(len(s) - 1)}


def align(d, rows, pages, events, method):
    from bisect import bisect_right

    starts = [e[0] for e in events]
    tokens = [grams(p["slide"]) for p in pages]
    blocks = []
    for i, row in enumerate(rows):
        a, b = row["start"], row["end"]
        if not (0 <= a < b and math.isfinite(b)) or not row["text"].strip():
            raise ValueError("无效字幕")
        num = None
        if events:
            j = bisect_right(starts, (a + b) / 2) - 1
            if j >= 0:
                num = events[j][1]
        elif tokens:
            context = grams("".join(r["text"] for r in rows[max(0, i - 1) : i + 2]))
            scores = [
                len(t & context) / max(1, len(t) ** 0.5) if len(t & context) >= 2 else 0
                for t in tokens
            ]
            if max(scores) > 0 and scores.count(max(scores)) == 1:
                num = scores.index(max(scores)) + 1
        if num is not None and not 1 <= num <= len(pages):
            raise ValueError("页码超出课件范围")
        if (
            not blocks
            or blocks[-1]["page"] != num
            or a - blocks[-1]["start"] >= 240
            or a - blocks[-1]["end"] > 35
        ):
            page = pages[num - 1] if num else {"page": None, "slide": "", "image": ""}
            blocks.append(
                dict(
                    **page,
                    id=f"{d.name}-{len(blocks) + 1:03}",
                    lesson=d.name,
                    start=a,
                    end=b,
                    method=method if num else "未对齐",
                    rows=[],
                )
            )
        blocks[-1]["end"] = max(b, blocks[-1]["end"])
        blocks[-1]["rows"].append(row)
    return blocks


def checked_rows(rows, duration):
    """Accept minor encoder rounding at the end, never create an invalid seek."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("字幕为空或格式无效")
    result = []
    for r in rows:
        if (
            not isinstance(r, dict)
            or not isinstance(r.get("text"), str)
            or not r["text"].strip()
            or any(type(r.get(k)) not in (float, int) for k in ("start", "end"))
            or not 0 <= r["start"] < r["end"] <= duration + 4
            or r["start"] >= duration
        ):
            raise ValueError("无效字幕或时间超出录音范围，请核对秒数和音轨")
        result.append({"start": r["start"], "end": min(duration, r["end"]), "text": r["text"]})
    return sorted(result, key=lambda r: r["start"])


def check_events(events, pages, duration):
    last = -1
    if not isinstance(events, list):
        raise ValueError("时间轴应是列表")
    for item in events:
        if not isinstance(item, list) or len(item) != 2:
            raise ValueError("每次翻页须含秒数和页码")
        t, n = item
        if type(t) not in (int, float) or not 0 <= t < duration or t <= last:
            raise ValueError("翻页时间须严格递增并在录音范围内")
        if n is not None and (type(n) is not int or not 1 <= n <= len(pages)):
            raise ValueError("页码超出课件范围")
        last = t


def prepare(d, source=None, video=None, model="small"):
    duration = audio(source or d / "audio.m4a", d)
    rows = read(d / "segments.json")
    if rows is None:
        rows = transcribe(d, model)
        if not rows:
            raise ValueError("未检测到可转写语音")
    rows = checked_rows(rows, duration)
    pages = render(d)
    events = read(d / "timing.json", [])
    method = "指定时间轴"
    if not pages and not video and (d / "markers.json").exists():
        marks = read(d / "markers.json")
        if (
            marks
            and 0 <= marks[0][0]
            and marks[-1][0] < duration
            and all(
                n == i + 1 and (i == 0 or t > marks[i - 1][0]) for i, (t, n) in enumerate(marks)
            )
        ):
            pages = [
                {"page": n, "seekTime": t, "image": "", "slide": "", "referenceOnly": True}
                for t, n in marks
            ]
            if not events:
                events = marks
                method = "平台翻页时间 · 按字幕中点定位"
    if not events and video:
        method = "屏幕匹配 · 约 2 秒采样" if pages else "屏幕截帧 · 约 2 秒采样"
        events = [e for e in timeline(video, d, pages) if e[0] < duration]
    elif not events:
        method = "文字推测 · 请核对"
    check_events(events, pages, duration)
    blocks = align(d, rows, pages, events, method)
    write(d / "segments.json", rows)
    write(d / "pages.json", pages)
    course_path(d, "转写.txt").write_text(
        "\n".join(f"[{clock(r['start'])}–{clock(r['end'])}] {r['text']}" for r in rows), "utf-8"
    )
    write(d / "blocks.json", blocks)
    return blocks
