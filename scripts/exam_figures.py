"""Opt-in figures only from a verified slide page or the matched exam document."""

import base64
import io
import re
from html import escape
from zipfile import BadZipFile, ZipFile

MAX_BYTES = 12 * 1024 * 1024


def _image(data, label):
    if len(data) > MAX_BYTES:
        raise ValueError("题图过大")
    src = base64.b64encode(data).decode("ascii")
    return f'<img loading="lazy" alt="{escape(label)}" src="data:image/png;base64,{src}">'


def _slide(passage):
    import pypdfium2 as pdf

    if passage.path.suffix.lower() != ".pdf" or not passage.page:
        raise ValueError("仅支持已定位的 PDF 课件页")
    with pdf.PdfDocument(passage.path) as doc:
        page = doc[passage.page - 1]
        try:
            scale = min(2, 1400 / max(page.get_size()))
            bitmap = page.render(scale=scale)
            try:
                buf = io.BytesIO()
                bitmap.to_pil().save(buf, "PNG")
                return _image(buf.getvalue(), passage.location)
            finally:
                bitmap.close()
        finally:
            page.close()


def _pictures(passage, names):
    from PIL import Image

    if passage.path.suffix.lower() != ".docx":
        raise ValueError("题图需来自当前试题的 Word 文件")
    if any(not isinstance(name, str) for name in names) or len(set(names)) != len(names):
        raise ValueError("请核对试题插图名，勿重复")
    result = []
    with ZipFile(passage.path) as doc:
        for name in names:
            if not re.fullmatch(r"[\w-]+\.(?:png|jpe?g)", name, re.IGNORECASE):
                raise ValueError("请填写试卷内嵌图的文件名")
            if doc.namelist().count("word/media/" + name) != 1:
                raise ValueError("试题内嵌图无法唯一定位")
            member = doc.getinfo("word/media/" + name)
            if member.file_size > MAX_BYTES:
                raise ValueError("试题插图过大")
            try:
                picture = Image.open(io.BytesIO(doc.read(member)), formats=["PNG", "JPEG"])
            except Image.DecompressionBombError as exc:
                raise ValueError("请先拆分大图") from exc
            with picture as image:
                if image.width * image.height > 20_000_000:
                    raise ValueError("请先拆分大图")
                image.thumbnail((1500, 1200))
                buf = io.BytesIO()
                image.convert("RGBA").save(buf, "PNG")
                result.append(_image(buf.getvalue(), passage.location + " · " + name))
    return "".join(result)


def figures(slide, paper, card):
    show = card.get("slidePage", False)
    names = card.get("paperImages", [])
    if type(show) is not bool or not isinstance(names, list) or len(names) > 6:
        raise ValueError("请核对插图设置")
    try:
        return _slide(slide) if show else "", _pictures(paper, names) if names else ""
    except (ImportError, OSError, KeyError, RuntimeError, BadZipFile, SyntaxError) as exc:
        raise ValueError("无法读取与摘句关联的本地插图") from exc
