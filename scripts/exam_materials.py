"""Read only the two sets of local study materials explicitly supplied by the user."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from media import course_path

SUPPORTED = {".txt", ".md", ".pptx", ".docx", ".pdf"}


@dataclass(frozen=True)
class Passage:
    location: str
    text: str
    path: Path
    page: int


def supplied(root, flag, role):
    """A named upload folder is opt-in. Never mine lessons/, Downloads or the whole course."""
    sources = flag or [course_path(root, "用户提供", role)]
    result = []
    for path in sources:
        if path.is_symlink():
            continue
        paths = sorted(path.iterdir()) if path.is_dir() else [path]
        for item in paths:
            if (
                item.name.startswith((".", "~$"))
                or item.is_symlink()
                or item.suffix.lower() not in SUPPORTED
                or not item.is_file()
                or not item.stat().st_size
            ):
                continue
            # Do not treat our own generated notes, examples or downloaded slides as uploads.
            local = item.resolve()
            if local.parent == root.resolve() and local.suffix.lower() == ".md":
                if local.stem in {
                    "逐页讲义",
                    "口头补充",
                    "复习问答",
                    "例题册",
                    "自学教材",
                    "考试原话",
                    "AI考点预测",
                    "待核对",
                }:
                    continue
            if local.is_relative_to(root.resolve() / "lessons"):
                continue
            if local not in result:
                result.append(local)
    return result


def office_pages(path):
    with ZipFile(path) as doc:
        if path.suffix.lower() == ".docx":
            xml = [("word/document.xml", "正文")]
        else:
            slides = sorted(
                int(m[1])
                for key in doc.namelist()
                if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", key))
            )
            # Keep the physical slide number unless the file specifies a display order.
            xml = [(f"ppt/slides/slide{i}.xml", f"幻灯片 {i}") for i in slides]
            if (
                "ppt/presentation.xml" in doc.namelist()
                and "ppt/_rels/presentation.xml.rels" in doc.namelist()
            ):
                tree = ElementTree.fromstring(doc.read("ppt/presentation.xml"))
                rels = ElementTree.fromstring(doc.read("ppt/_rels/presentation.xml.rels"))
                targets = {r.get("Id"): r.get("Target", "") for r in rels}
                order = []
                for slide in tree.findall("./{*}sldIdLst/{*}sldId"):
                    rid = next((v for k, v in slide.attrib.items() if k.endswith("}id")), None)
                    name = targets.get(rid, "").removeprefix("/ppt/")
                    if re.fullmatch(r"slides/slide\d+\.xml", name):
                        order.append(("ppt/" + name, f"第 {len(order) + 1} 页"))
                if order:
                    xml = order
        for name, label in xml:
            if doc.getinfo(name).file_size > 32 * 1024 * 1024:
                raise ValueError("请把大型 Office 文件分成小节")
            body = ElementTree.fromstring(doc.read(name))
            lines = [
                "".join(node.text or "" for node in para.iterfind(".//{*}t"))
                for para in body.iterfind(".//{*}p")
            ]
            yield label, "\n".join(lines)


def pages(path):
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        yield "正文", path.read_text("utf-8-sig")
    elif suffix == ".pdf":
        try:
            import pypdfium2 as pdf
        except ImportError as exc:
            raise ValueError("读取 PDF 需安装 requirements-local.txt") from exc
        try:
            with pdf.PdfDocument(path) as doc:
                for idx in range(len(doc)):
                    page = doc[idx]
                    try:
                        text = page.get_textpage()
                        try:
                            yield f"第 {idx + 1} 页", text.get_text_bounded()
                        finally:
                            text.close()
                    finally:
                        page.close()
        except pdf.PdfiumError as exc:
            raise ValueError("PDF 无法读取") from exc
    else:
        yield from office_pages(path)


def parts(text):
    # Preserve question numbers and headings. Keep each excerpt small for later review.
    group = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if group and (
            len(group) + len(line) > 800
            or re.match(r"#{1,6}\s|第.{1,6}题|^\d+(?:[.．](?!\d)|[、)])\s*", line)
        ):
            yield group
            group = ""
        while len(line) > 800:
            yield line[:800]
            line = line[800:]
        group = (group + "\n" + line).strip()
    if group:
        yield group


def extract(files, seen):
    passages = []
    skipped = 0
    for path in files:
        try:
            with path.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").digest()
            if digest in seen:
                skipped += 1
                continue
            batch = []
            for page, (loc, text) in enumerate(pages(path), 1):
                groups = list(parts(text))
                for n, part in enumerate(groups, 1):
                    if not any(ch.isalnum() for ch in part):
                        continue
                    where = f"{path.name} · {loc}"
                    if len(groups) > 1:
                        where += f" · 段 {n}"
                    batch.append(Passage(where, part, path, page))
        except (OSError, ValueError, BadZipFile, KeyError, RuntimeError, ElementTree.ParseError):
            skipped += 1
            continue
        if batch:
            seen.add(digest)
            passages.extend(batch)
        else:
            skipped += 1
    return passages, skipped


def inputs(root, args):
    """Check BOTH roles before opening either file or any synthesis plan."""
    if args.quotes_only:
        return [], [], "按要求仅整理考试原话。"
    slides = supplied(root, args.slides, "课件")
    papers = supplied(root, args.papers, "真题")
    missing = [role for role, items in (("课件", slides), ("真题", papers)) if not items]
    if missing:
        return [], [], "缺少用户提供的可用" + "和".join(missing) + "，本次跳过复习文档。"
    seen = set()
    slides, n = extract(slides, seen)
    if not slides:
        return [], [], "课件未读到文字。请核对格式、依赖或补充校对后的文字版，已跳过复习文档。"
    papers, m = extract(papers, seen)
    if not papers:
        return [], [], "真题未读到独立文字内容。请排查重复、扫描件或格式，已跳过复习文档。"
    warning = f"已略过 {n + m} 份重复或未能读取的文件。" if n + m else ""
    return slides, papers, warning
