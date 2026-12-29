"""Student-facing, local exam handouts. Quoting and synthesis are separate operations."""

import hashlib
import re
from html import escape as esc
from pathlib import Path
from string import Template

from media import atomic_output, clock, course_path, quote_time, read

QUOTES = "考试原话与录音定位.html"
REVIEW = "考点复习文档.html"


def label(lesson):
    return re.sub(r"^(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})-\d+$", r"\1 \2:\3", lesson)


def save(root, name, section, body):
    try:
        meta = read(course_path(root, "course.json"), {})
    except (ValueError, OSError):
        meta = {}
    course = " · ".join(
        str(meta[k])
        for k in ("course", "teacher", "term")
        if isinstance(meta, dict) and meta.get(k)
    )
    template = Template(Path(__file__).with_name("exam_output.html").read_text("utf-8"))
    page = template.substitute(
        title=esc(Path(name).stem), section=section, course=esc(course), body=body
    )
    with atomic_output(course_path(root, name)) as temp:
        temp.write_text(page, "utf-8")


def play(entry):
    lesson = entry["lesson"]
    start = entry["cue"]
    when = esc(label(lesson)) + " · " + clock(start)
    stamp = f"{when}–{clock(entry['end'])}　{start} 秒"
    if not entry["audio"]:
        return f'<span class="meta">{stamp} · 缺本地录音</span>'
    return (
        f'<button data-lesson="{esc(lesson)}" data-seek="{start}" data-when="{when}">'
        f"▷ 回听 {stamp}</button>"
    )


def record(row, lesson, audio, topic, kind, quote, cue, status, note=""):
    if not all(isinstance(x, str) and x.strip() for x in (topic, kind, quote)):
        raise ValueError("请核对原话、考点及类别")
    if (
        not isinstance(note, str)
        or quote not in row["text"]
        or type(cue) not in (float, int)
        or not row["start"] <= cue < row["end"]
    ):
        raise ValueError("请核对原话和时间范围")
    identity = f"{lesson}\n{row['start']}\n{row['text']}"
    return dict(
        anchor="q" + hashlib.sha256(identity.encode()).hexdigest()[:20],
        lesson=lesson,
        start=row["start"],
        end=row["end"],
        cue=cue,
        topic=topic,
        quote=quote,
        kind=kind,
        status=status,
        note=note,
        text=row["text"],
        audio=audio,
    )


def entries(root, data, transcripts, collect):
    # The full transcript never enters the output. Pairs of lesson and start time identify rows.
    audio = {item["lesson"]: item["audio"] for item in data["lessons"]}
    events = {}
    warnings = []
    for item in data["lessons"]:
        lesson = item["lesson"]
        for hit in item["hits"]:
            for row in hit["matched"]:
                key = (lesson, row["start"], row["text"])
                events[key] = record(
                    row,
                    lesson,
                    item["audio"],
                    "、".join(hit["terms"]),
                    " · ".join(hit["labels"]),
                    row["text"],
                    row["start"],
                    "自动命中",
                )
    chosen = set(events)

    # Reuse exam notes only after the existing source and quotation checks and a second
    # match against the current transcript. Never read predictions as teacher speech.
    try:
        has_notes = any(course_path(root, "notes").glob("*.json"))
    except (ValueError, OSError):
        has_notes = False
        warnings.append("未读取原有手记，请核对目录。")
    if has_notes:
        try:
            blocks = collect(root)
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            blocks = []
            warnings.append("已有手记未通过核对，保留当前转写供回听。")
        valid = {
            (key, r["start"], r["text"], r.get("block"))
            for key, rows in transcripts.items()
            for r in rows
        }
        for block in blocks:
            ans = block.get("analysis") or {}
            for e in ans.get("exam", []):
                cue = quote_time(block, e["quote"], e.get("cueTime"))
                row = next(
                    r
                    for r in block["rows"]
                    if r["start"] <= cue < r["end"] and e["quote"] in r["text"]
                )
                lesson = block["lesson"]
                key = (lesson, row["start"], row["text"])
                if (*key, block["id"]) not in valid or (data["only"] and key not in chosen):
                    continue
                events[key] = record(
                    row,
                    lesson,
                    audio[lesson],
                    ans["title"],
                    e["kind"] or "考试提示",
                    e["quote"],
                    cue,
                    "手记摘录",
                )
                events[key]["chapter"] = ans.get("chapter", {})
    try:
        checks = read(course_path(root, "考点核对.json"), [])
        if not isinstance(checks, list):
            raise ValueError()
    except (ValueError, OSError):
        warnings.append("考点核对.json 格式有误，本次未使用。")
        checks = []
    for num, item in enumerate(checks, 1):
        try:
            lesson, start, quote = item["lesson"], item["start"], item["quote"]
            if type(start) not in (int, float) or not isinstance(quote, str) or not quote.strip():
                raise ValueError()
            (row,) = [r for r in transcripts[lesson] if r["start"] == start and quote in r["text"]]
            key = (lesson, start, row["text"])
            if data["only"] and key not in chosen:
                continue
            if item["status"] == "排除":
                events.pop(key, None)
                continue
            if item["status"] not in ("已回听", "待回听"):
                raise ValueError()
            events[key] = record(
                row,
                lesson,
                audio[lesson],
                item["topic"],
                item["kind"],
                quote,
                item.get("cueTime", start),
                item["status"],
                item.get("note", ""),
            )
        except (KeyError, TypeError, ValueError):
            warnings.append(f"核对记录第 {num} 条与当前原文或时间不符，未采用。")
    return [events[k] for k in sorted(events)], warnings


def card(item):
    cue = play(item)
    topic, kind, status, quote, note = (
        esc(item[k]) for k in ("topic", "kind", "status", "quote", "note")
    )
    content = f"<blockquote>{quote}</blockquote>"
    if item["text"] != item["quote"]:
        content += f'<details class="quote-full"><summary>看整行转写</summary><p class="source">{esc(item["text"])}</p></details>'
    if note:
        content += f"<p>核对说明　{note}</p>"
    return (
        f'<article id="{item["anchor"]}"><div class="row"><h3>{topic}</h3>'
        f'<span class="tag">{status}</span></div><p class="meta">{kind}</p>'
        f'{content}<div class="row">{cue}</div></article>'
    )


def quote_body(data, events, warnings):
    lessons = data["lessons"]
    usable = sum(bool(i["lines"]) for i in lessons)
    reviewed = sum(x["status"] == "已回听" for x in events)
    top = (
        f"<p>共 {len(lessons)} 节课，{usable} 节有转写。已标记回听核对 {reviewed} 条。"
        "摘句取自转写或校订稿，听辨以原声为准。时间从本节课开头算。</p>"
        '<p class="meta screen">回听请把本页留在课程目录中。'
        '<a href="考点线索.html">查看检索前后文与缺失课次</a></p>'
    )
    issues = [f"{label(i['lesson'])} · {'、'.join(i['issues'])}" for i in lessons if i["issues"]]
    if issues:
        top += (
            "<details><summary>资料缺口</summary>"
            + "".join(f"<p>{esc(t)}</p>" for t in issues)
            + "</details>"
        )
    top += "".join(f'<p class="warn">{esc(w)}</p>' for w in warnings)
    if not events:
        top += '<p class="warn">未找到可列出的提示。可换口头用语补查，不能由此推断免考。</p>'
    for tags, title, intro in [
        (("已回听",), "已回听的教师原话", "依据本地核对记录，留意考核范围与否定词。"),
        (
            ("手记摘录", "待回听"),
            "考试相关摘录",
            "逐字匹配当前转写。发言人、数字与适用条件仍待回听。",
        ),
        (
            ("自动命中",),
            "待核对的转写",
            "可能包含学生提问、其他考试或误识别，不计作老师的考试要求。",
        ),
    ]:
        group = [x for x in events if x["status"] in tags]
        if tags == ("已回听",):
            group.sort(key=lambda e: e["lesson"], reverse=True)
            group.sort(
                key=lambda e: (
                    0
                    if re.search(r"考试形式|考试时间|考试安排", e["kind"])
                    else 1
                    if re.search(r"不作|不考|限定|复习安排|答疑|范围", e["kind"])
                    else 2
                )
            )
        rows = [card(x) for x in group]
        if rows:
            cls = ' class="pending"' if "自动命中" in tags else ""
            top += (
                f'<section{cls}><h2>{title} · {len(rows)}</h2><p class="meta">{intro}</p>'
                + "".join(rows)
                + "</section>"
            )
    return top


def deliver(root, data, transcripts, args, collect):
    from exam_materials import inputs

    events, warnings = entries(root, data, transcripts, collect)
    body = quote_body(data, events, warnings)
    # Commit the independent first deliverable even if a supplementary file later fails.
    save(root, QUOTES, "录音依据", body)
    print(f"已生成 {QUOTES}。")
    ready = False
    try:
        slides, papers, message = inputs(root, args)
    except (ValueError, OSError):
        slides, papers, message = [], [], "未能读取指定材料，请检查目录或权限。本次跳过复习文档。"
    if slides and papers:
        from exam_review import render

        try:
            review = render(root, slides, papers, events, play, QUOTES)
        except (ValueError, TypeError, OSError, OverflowError):
            message = "复习编排或出处未通过核对，请检查必填字段、摘句及录音定位。本次跳过复习文档。"
        else:
            try:
                save(
                    root,
                    REVIEW,
                    "复习与练习",
                    f'<p class="warn">{esc(message)}</p>' + review if message else review,
                )
            except (ValueError, OSError):
                message = "复习文档保存失败，请检查输出位置和权限。"
            else:
                ready = True
    if ready:
        print(f"已生成 {REVIEW}。")
        status = f'<p class="screen"><a href="{REVIEW}">打开考点复习文档</a></p>'
    else:
        status = ""
        if not (root / REVIEW).is_symlink() and (root / REVIEW).is_file():
            message += "保留上次的文档，本次未更新。"
    if message:
        print(message)
        status += f'<p class="meta">{esc(message)}</p>'
    save(root, QUOTES, "录音依据", status + body)
