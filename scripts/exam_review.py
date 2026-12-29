"""Prepare a printable review from supplied slide and paper excerpts, offline."""

import re
from html import escape as esc

from exam_clues import normalize
from exam_figures import figures, worked_figure
from media import course_path, read

KEYS = ("topic", "slide", "paper", "method", "pitfall", "exercise", "solution")


def locate(passages, needle, filename=None):
    found = [
        p for p in passages if needle in p.text and (filename is None or p.path.name == filename)
    ]
    if len(found) != 1:
        raise ValueError("摘句必须唯一定位到材料中的一段")
    return found[0]


def planned(plan, slides, papers, events):
    """Recheck both sources and every optional recording reference at render time."""
    if not isinstance(plan, list) or not plan:
        raise ValueError("需要非空的编排列表")
    for item in plan:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(k), str) or not item[k].strip() for k in KEYS
        ):
            raise ValueError("编排缺少必填项")
        if not isinstance(item.get("concept", ""), str):
            raise ValueError("要点需为文字")
        slide = locate(slides, item["slide"], item.get("slideFile"))
        paper = locate(papers, item["paper"], item.get("paperFile"))
        cue = None
        if "source" in item:
            src = item["source"]
            if (
                not isinstance(src, dict)
                or type(src.get("start")) not in (int, float)
                or not isinstance(src.get("quote"), str)
                or not src["quote"].strip()
            ):
                raise ValueError("回听定位无效")
            (cue,) = [
                i
                for i, e in enumerate(events, 1)
                if e["status"] != "自动命中"
                and src.get("lesson") == e["lesson"]
                and src["start"] == e["start"]
                and src["quote"] in e["quote"]
            ]
        yield slide, paper, cue, item


def terms(text):
    """Lexical overlap is a reading aid, not exam evidence."""
    tokens = set()
    for word in re.findall(r"[a-zA-Z]{2,}|[\u3400-\u9fff]{2,}", text.lower()):
        if word.isascii():
            tokens.add(word)
        else:
            tokens.update(word[i : i + 2] for i in range(len(word) - 1))
    return tokens - set(
        "考试 历年 试题 真题 公式 第题 证明 已知 计算 结果 求出 选择 以下 说明 课程 课件 练习 示例 得到 方法 答案".split()
    )


def automatic(slides, papers, events):
    """Pair by shared text only. Keep unpaired sources separate."""
    index = [terms(p.text) for p in slides]
    titles = [normalize(p.text.splitlines()[0].lstrip("# ")) for p in slides]
    notes = [
        (i, normalize(e["topic"]))
        for i, e in enumerate(events, 1)
        if e["status"] != "自动命中" and len(normalize(e["topic"])) >= 2
    ]
    for paper in papers:
        words = terms(paper.text)
        question = normalize(paper.text)
        # Prefer a literal topic/title over incidental overlap elsewhere on a long page.
        scores = [
            (len(title) >= 2 and title in question, len(words & keys))
            for title, keys in zip(titles, index, strict=True)
        ]
        top = max(scores)
        if top == (False, 0) or scores.count(top) != 1:
            continue
        best = scores.index(top)
        slide = slides[best]
        slide_text = normalize(slide.text)
        cue = next((i for i, topic in notes if topic in question and topic in slide_text), None)
        note = events[cue - 1] if cue else {}
        chapter = note.get("chapter", {})
        title = slide.text.splitlines()[0].lstrip("# ").strip()[:44]
        yield (
            slide,
            paper,
            cue,
            dict(
                topic=note.get("topic") or title or slide.location,
                concept=chapter.get("正式定义", ""),
                method=chapter.get("如何应用", ""),
                pitfall=chapter.get("易错点", ""),
            ),
        )


def excerpt(label, p, page_image=""):
    if page_image:
        return f'<p class="place">{label}　{esc(p.location)}</p>{page_image}'
    text = re.sub(r"^#{1,6}\s+", "", p.text)
    return f'<p class="place">{label}　{esc(p.location)}</p><p class="source">{esc(text)}</p>'


def render(root, slides, papers, events, play, quotes_file):
    path = course_path(root, "复习编排.json")
    guided = path.is_file()
    overview = ""
    if guided:
        plan = read(path)
        if isinstance(plan, dict):
            overview = plan.get("overview", "")
            if not isinstance(overview, str):
                raise ValueError("复习导读需为文字")
            plan = plan.get("cards")
        cards = list(planned(plan, slides, papers, events))
    else:
        cards = list(automatic(slides, papers, events))
    intro = f'<p>整理出 {len(cards)} 组练习。<span class="guide-help">先独立作答，再展开课件与解法核对。</span></p>'
    if guided:
        intro = (
            '<p class="screen"><button id="quiz" aria-pressed="false">闭卷自测</button>'
            '　<span class="meta">只看题目和变式，可按当前筛选打印。</span></p>' + intro
        )
        if overview:
            intro += f'<div class="panel source">{esc(overview)}</div>'
        intro += (
            '<p class="quiz-label">闭卷自测　先独立完成原题，再试变式。</p>'
            '<p class="meta guide-help">解法与变式为复习笔记。试题出现过、课堂讲过，都不等于今年必考。</p>'
        )
        intro += (
            '<div class="contents">'
            + "".join(
                f'<a href="#practice-{n}">{n:02}　{esc(card["topic"])}</a>'
                for n, (*_, card) in enumerate(cards, 1)
            )
            + "</div>"
        )
    else:
        intro += '<p class="warn">本地速查版按共同词语配对，可能有误。手记中的方法仅作练习参考，未据此推断考试范围。</p>'
    sections = []
    used = set()
    for i, (slide, paper, cue, card) in enumerate(cards, 1):
        used.update((slide, paper))
        title = esc(card["topic"])
        keywords = esc(" ".join(re.findall(r"[a-zA-Z]{3,}|[\u3400-\u9fff]{2,}", slide.text))[:400])
        item = f'<article id="practice-{i}" data-terms="{keywords}"><h3>{i:02}<span class="guide-help">　{title}</span></h3><div class="evidence">'
        if cue:
            e = events[cue - 1]
            item += (
                f'<p class="place"><a href="{quotes_file}#{e["anchor"]}">课堂依据</a> · '
                f"{esc(e['status'])} · {esc(e['kind'])}</p><blockquote>{esc(e['quote'])}</blockquote>"
            )
            if e.get("note"):
                item += f'<p class="meta">核对说明　{esc(e["note"])}</p>'
            item += play(e)
        else:
            item += '<p class="meta">材料练习 · 未关联教师原话</p>'
        page_image, pictures = figures(slide, paper, card)
        item += "</div>" + excerpt("试题", paper) + pictures
        item += "<details><summary>对照课件与解法</summary>" + excerpt("课件", slide, page_image)
        for key, desc in [("concept", "要点"), ("method", "解题步骤"), ("pitfall", "易错处")]:
            if card.get(key):
                item += f'<p class="source"><b>{desc}</b>　{esc(card[key])}</p>'
        item += worked_figure(root, card)
        item += "</details>"
        if guided:
            item += (
                f'<p class="source"><b>自测变式</b>　{esc(card["exercise"])}</p>'
                f'<details><summary>核对自测答案</summary><p class="source">{esc(card["solution"])}</p></details>'
            )
        sections.append(item + "</article>")
    if sections:
        group = "guided" if guided else "automatic"
        intro += (
            f'<section class="{group}"><h2 class="screen">按题复习</h2>'
            + "".join(sections)
            + "</section>"
        )
    for role, sources in (("试题", papers), ("课件", slides)):
        extra = [p for p in sources if p not in used]
        if guided:
            intro += f'<p class="meta more">已核对出处的{role}片段 {len(sources) - len(extra)} 段，{len(extra)} 段未选用。</p>'
        elif extra:
            intro += f"<section><h2>未配对的{role} · {len(extra)}</h2>"
            intro += (
                "".join("<article>" + excerpt(role, p) + "</article>" for p in extra) + "</section>"
            )
    return intro
