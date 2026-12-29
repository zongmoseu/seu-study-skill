"""Find review cues in one local SEU class. Never treat hits as verified exam quotes."""

import json
import math
import re
import unicodedata
from pathlib import Path

from media import atomic_output, course_path, official, read, write

# These are listening prompts, not intent or importance classifiers.
GROUPS = {
    "考试与范围": "考试 期末 期中 考核 考查 考察内容 考卷 试卷 出题 命题 考点 考题 复习范围 复习大纲 复习提纲 考纲 开卷 闭卷",
    "否定与限定": "不考 不会考 不用考 不必考 不要考 不需要考 不出题 不会出 免考 不要求 不做要求 不作要求 一般了解 不需要背 不用背 不用记 不用掌握 不要求推导 了解即可 了解就行 只要求 只考",
    "题型与分值": "大题 小题 判断题 填空 选择题 简答题 画图题 作图题 计算题 证明题 综合题 最后一问 分值 占几分 给几分 扣几分 多少分 占比",
    "要求与提醒": "必考 要考 会考 考不考 经常考 一定要会 要会算 要会用 要会画 要会写 要会做 要掌握 必须掌握 重点 难点 容易错",
    "往届与变式": "往年 历年 去年考 考过 真题 原题 换个条件 换个数字 改个数字 改改数字 变个形式 串起来 举一反三",
    "其他考核场景": "考研 研究生考试 补考 重修 竞赛 随堂测验 小测 平时分 期中",
}
FAILURES = {
    "NotStarted": "尚未获取",
    "ReplayUnavailable": "回放暂不可用",
    "NoTeachingSpeech": "本地录音未检出授课语音",
    "MediaDenied": "媒体访问受限",
}


def normalize(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).casefold())


def vocabulary(terms, only):
    if any(not normalize(t) for t in terms) or (only and not terms):
        raise ValueError("请用 --term 提供非空检索词")
    words = {}
    groups = {} if only else GROUPS
    for label, group in [(k, v.split()) for k, v in groups.items()] + [("自选词", terms)]:
        for term in group:
            words.setdefault(normalize(term), set()).add(label)
    return words


def clean(rows):
    """Keep transcript text and sub-second times verbatim, without unrelated metadata."""
    if not isinstance(rows, list):
        raise ValueError()
    result = []
    for r in rows:
        if (
            not isinstance(r, dict)
            or not isinstance(r.get("text"), str)
            or not r["text"].strip()
            or not all(
                type(r.get(k)) in (int, float) and math.isfinite(r[k]) for k in ("start", "end")
            )
            or not 0 <= r["start"] < r["end"]
        ):
            raise ValueError()
        result.append({k: r[k] for k in ("start", "end", "text")})
    return sorted(result, key=lambda x: x["start"])


def transcript(folder, issues):
    # Resolve paths before parsing. Never fall back through symlinks or merge stale copies.
    segments, blocks, raw = (
        course_path(folder, name + ".json") for name in ("segments", "blocks", "official")
    )
    try:
        rows = clean(read(segments, []))
    except (ValueError, OverflowError):
        issues.append("segments 时间或文字异常")
        rows = []
    tagged = []
    try:
        parts = read(blocks, [])
        if not isinstance(parts, list):
            raise ValueError()
        ids = set()
        for part in parts:
            if (
                not isinstance(part, dict)
                or part.get("lesson") != folder.name
                or not isinstance(part.get("id"), str)
                or not re.fullmatch(r"[\w-]+", part["id"])
                or part["id"] in ids
            ):
                raise ValueError()
            ids.add(part["id"])
            tagged.extend((r, part["id"]) for r in clean(part.get("rows")))
        tagged.sort(key=lambda item: item[0]["start"])
    except (ValueError, OverflowError):
        issues.append("blocks 片段格式异常")
        tagged = []
    if rows and blocks.is_file() and rows != [r for r, _ in tagged]:
        issues.append("转写与片段不一致，仅查 segments，核对后再引用")
        return rows, "segments"
    if tagged:
        return [dict(r, block=bid) for r, bid in tagged], "segments" if rows else "blocks"
    if rows:
        return rows, "segments"
    if raw.is_file():
        try:
            data = read(raw)
            if isinstance(data, list) and (rows := clean(official(data))):
                issues.append("仅有平台字幕，时轴待核对")
                return rows, "official"
        except (ValueError, TypeError, AttributeError, OverflowError, KeyError):
            pass
        issues.append("平台字幕不可定位")
    issues.append("缺少可定位转写")
    return [], ""


def mask(text):
    # Avoid matching “不考” in “不考虑” or “重点” in a school name. Keep offsets stable.
    return re.sub(r"考虑|考察(?!内容)|重点(?:中学|小学|实验室)", lambda m: "·" * len(m[0]), text)


def matches(rows, words, context):
    # Join only words split over a short boundary. Preserve both original rows for review.
    previous = ""
    events = []
    for i, row in enumerate(rows):
        text = normalize(row["text"])
        close = i and 0 <= row["start"] - rows[i - 1]["end"] <= 2
        # Custom terms always search the unmasked text, including common false positives.
        pair = previous + text if close else text
        filtered = mask(pair)
        boundary = len(pair) - len(text)
        found, split = set(), set()
        for word, labels in words.items():
            source = pair if "自选词" in labels else filtered
            # A negative phrase must not also be tagged as an affirmative reminder.
            if word in ("会考", "要考", "必考") and "自选词" not in labels:
                source = re.sub(r"不(?:需)?" + word, lambda m: "·" * len(m[0]), source)
            if source.find(word, boundary) != -1:
                found.add(word)
            if close:
                pos = source.find(word, max(0, boundary - len(word) + 1))
                if 0 <= pos < boundary < pos + len(word):
                    split.add(word)
        previous = text
        if not (found or split):
            continue
        start = i - bool(split)
        if events and start <= events[-1][1]:
            start, _, earlier = events.pop()
            found.update(earlier)
        events.append((start, i, found | split))

    for first, last, keys in events:
        a, b = rows[first]["start"], max(r["end"] for r in rows[first : last + 1])
        left, right = first, last + 1
        while context and left and rows[left - 1]["end"] > a - context:
            left -= 1
        while context and right < len(rows) and rows[right]["start"] < b + context:
            right += 1
        yield {
            "start": a,
            "end": b,
            "terms": sorted(keys),
            "labels": sorted({label for k in keys for label in words[k]}),
            "before": rows[left:first],
            "matched": rows[first : last + 1],
            "after": rows[last + 1 : right],
        }


def scan(root, terms=(), only=False, context=30, *, transcripts=None):
    if not 0 <= context <= 300:
        raise ValueError("--context 需要 0 到 300 之间的整数秒")
    words = vocabulary(terms, only)
    base = course_path(root, "lessons")
    try:
        failures = dict(read(course_path(root, "failures.json"), []))
    except (TypeError, ValueError) as exc:
        raise ValueError("请核对 failures.json 的格式") from exc
    keys = set(failures)
    if base.is_dir():
        keys.update(d.name for d in base.iterdir() if d.is_dir() and not d.name.startswith("."))
    if not keys:
        raise ValueError("未找到课次。请把 --root 指向一个教学班的课程目录")
    if any(not isinstance(k, str) or not re.fullmatch(r"[\w-]+", k) for k in keys):
        raise ValueError("课次名称无效，请核对目录及失败清单")
    lessons = []
    for key in sorted(keys):
        folder = course_path(base, key)
        issues = []
        if key in failures:
            issues.append(FAILURES.get(str(failures[key]), "获取未完成"))
        audio = course_path(folder, "audio.m4a")
        playable = audio.is_file() and audio.stat().st_size > 0
        if not playable:
            issues.append("缺本地录音")
        rows, source = transcript(folder, issues)
        if transcripts is not None:
            transcripts[key] = rows
        lessons.append(
            {
                "lesson": key,
                "audio": playable,
                "source": source,
                "lines": len(rows),
                "issues": issues,
                "hits": list(matches(rows, words, context)),
            }
        )
    return {"context": context, "terms": list(terms), "only": only, "lessons": lessons}


def report(root, terms=(), only=False, context=30):
    transcripts = {}
    data = scan(root, terms, only, context, transcripts=transcripts)
    target = course_path(root, "考点线索.html")
    raw = course_path(root, "考点线索.json")
    template = Path(__file__).with_suffix(".html").read_text("utf-8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    with atomic_output(target) as temp:
        temp.write_text(template.replace("__CLUES__", payload), "utf-8")
    write(raw, data)
    lessons = data["lessons"]
    count = sum(bool(x["lines"]) for x in lessons)
    hits = sum(len(x["hits"]) for x in lessons)
    print(f"本地课次与失败记录共 {len(lessons)} 节，可检索 {count} 节，待核线索 {hits} 处。")
    return data, transcripts
