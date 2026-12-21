"""Generate the offline course overview from the same verified data as the reader."""

from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import quote

from media import clock, course_path, read


def outline_for(root, index):
    outline = read(course_path(root, "syllabus.json"), [])
    seen = set()
    if not isinstance(outline, list):
        raise ValueError("大纲需要按章排列的列表")
    for part in outline:
        if (
            not isinstance(part, dict)
            or not isinstance(part.get("title"), str)
            or not part["title"].strip()
            or not isinstance(part.get("intro", ""), str)
            or not isinstance(part.get("ids"), list)
            or not part["ids"]
        ):
            raise ValueError("大纲中每章须有标题和片段列表")
        for key in part["ids"]:
            if key not in index or key in seen:
                raise ValueError("大纲中的片段编号重复或无效 " + str(key))
            seen.add(key)
    # When a new lesson arrives, it should never silently join the final chapter.
    new = [k for k in index if k not in seen]
    if new and outline:
        outline.append({"title": "新增片段 · 待编排", "intro": "请更新课程大纲。", "ids": new})
    return outline, len(new)


def questions_for(root, index):
    questions = read(course_path(root, "questions.json"), [])
    if not isinstance(questions, list):
        raise ValueError("问答需要使用列表")
    result = []
    for item in questions:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("sources"), list)
            or not item["sources"]
            or not all(
                isinstance(item.get(k), str) and item[k].strip() for k in ("question", "answer")
            )
        ):
            raise ValueError("每个问题都需要答案和转写依据")
        sources = []
        for src in item["sources"]:
            b = index.get(src.get("id")) if isinstance(src, dict) else None
            text = src.get("quote") if b else None
            if not isinstance(text, str) or not text.strip():
                raise ValueError("问答的片段或引文无效")
            row = next((r for r in b["rows"] if text in r["text"]), None)
            if row is None:
                raise ValueError("找不到问答对应的逐字引文 " + b["id"])
            sources.append((b, row["start"], text))
        result.append((item["question"], item["answer"], sources))
    return result


def render(root, title, index, outline, unordered):
    groups = defaultdict(list)
    for b in index.values():
        groups[b["lesson"]].append(b)
    answers = [b["analysis"] for b in index.values() if b["analysis"]]
    failures = read(course_path(root, "failures.json"), [])
    questions = questions_for(root, index)
    total = len(index)
    uncertain = sum(not b["page"] or "推测" in b["method"] for b in index.values())
    candidates = sum(len(b["candidates"]) for b in index.values())
    reviews = sum(len(a.get("review", [])) for a in answers)
    counts = [
        ("课次", len(groups)),
        ("已整理", f"{len(answers)} / {total}"),
        ("例题", sum(len(a["examples"]) for a in answers)),
        ("转写引文", sum(len(a["exam"]) + len(a["extra"]) for a in answers)),
    ]
    stats = "".join(f"<div><strong>{n}</strong><span>{label}</span></div>" for label, n in counts)
    issues = [
        ("获取失败", len(failures)),
        ("待整理", total - len(answers)),
        ("待编排", unordered),
        ("页码待核或推测", uncertain),
        ("关键词候选", candidates),
        ("手动标记", reviews),
    ]
    status = "　·　".join(f"{k} {n}" for k, n in issues if n) or "所有片段均已整理并编入大纲"
    if failures:
        status += "。请查阅 failures.json，重新获取未完成的课次。"

    def link(b, text):
        return f'<a href="index.html#{quote(b["id"])}">{escape(text)}</a>'

    sections = []
    for c in outline:
        b = index[c["ids"][0]]
        sections.append(f"<li>{link(b, c['title'])}<p>{escape(c.get('intro', ''))}</p></li>")
    lessons = []
    for group in groups.values():
        b = group[0]
        label = b["where"].split(" · 片段 ")[0]
        count = sum(bool(row["analysis"]) for row in group)
        items = "".join(
            "<li>"
            + link(row, (row["analysis"] or {}).get("title", "待整理"))
            + " <small>"
            + clock(row["start"])
            + "</small></li>"
            for row in group
        )
        lessons.append(
            f"<details><summary>{escape(label)} <small>{count} / {len(group)}</small>"
            f"</summary><ol>{items}</ol></details>"
        )

    qa, notes = (
        [],
        ["# " + title + " ｜ 复习问答", "答案是学习整理，引用来自转写，重要结论请回听核对。"],
    )
    for question, answer, sources in questions:
        refs = []
        notes.extend(["## " + question, answer])
        for b, start, text in sources:
            audio = f"lessons/{quote(b['lesson'])}/audio.m4a#t={start}"
            refs.append(
                f"<blockquote>“{escape(text)}”<br>{link(b, b['where'])} "
                f'<a href="{audio}">回听 {clock(start)}</a></blockquote>'
            )
            notes.append(
                f"“{text}”　[{b['where']}](index.html#{b['id']}) · [回听 {clock(start)}]({audio})"
            )
        qa.append(
            f"<details><summary>{escape(question)}</summary><p>{escape(answer)}</p>"
            + "".join(refs)
            + "</details>"
        )
    if not questions:
        notes.append("尚未添加复习问答。可以先在阅读器中查找关键词并回听原文。")
    course_path(root, "复习问答.md").write_text("\n\n".join(notes) + "\n", "utf-8")
    page = Path(__file__).with_name("overview.html").read_text("utf-8")
    html = page.format(
        title=escape(title),
        stats=stats,
        status=escape(status),
        outline="".join(sections) or "<li>大纲待整理，先按课次阅读。</li>",
        lessons="".join(lessons),
        qa="".join(qa) or "<p>可在阅读器中检索关键词，结合转写整理答案。</p>",
    )
    course_path(root, "overview.html").write_text(html, "utf-8")
    return [(q, a, [(b["id"], t, s) for b, t, s in refs]) for q, a, refs in questions]
