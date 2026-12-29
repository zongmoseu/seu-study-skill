"""Keep original material separate from the learner’s own solution sketches."""

import base64
import io
import re
from html import escape
from zipfile import BadZipFile, ZipFile

from media import course_path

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


def _raster(data, label):
    from PIL import Image

    if len(data) > MAX_BYTES:
        raise ValueError("图片过大")
    try:
        picture = Image.open(io.BytesIO(data), formats=["PNG", "JPEG"])
    except Image.DecompressionBombError as exc:
        raise ValueError("请先拆分大图") from exc
    with picture as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("请先拆分大图")
        image.thumbnail((1700, 1300))
        buf = io.BytesIO()
        # Re-encode pixels without copying camera data, comments or input metadata.
        pixels = image.convert("RGBA")
        pixels.info.clear()
        pixels.save(buf, "PNG")
        return _image(buf.getvalue(), label)


def worked_figure(root, card):
    """An optional original explanatory diagram. Never displayed beside the question."""
    if "solutionFigure" not in card:
        return ""
    obj = card["solutionFigure"]
    if not isinstance(obj, dict):
        raise ValueError("请核对解题配图")
    name, alt = obj.get("file"), obj.get("alt")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[\w-]+\.(?:png|jpe?g)", name, re.IGNORECASE)
        or not isinstance(alt, str)
        or not alt.strip()
    ):
        raise ValueError("请提供解题配图文件名和图意")
    path = course_path(root, "解题配图", name)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("请检查解题配图")
    try:
        with path.open("rb") as stream:
            picture = _raster(stream.read(MAX_BYTES + 1), "自绘解题图 · " + alt)
    except (ImportError, OSError, RuntimeError, SyntaxError) as exc:
        raise ValueError("无法读取解题配图") from exc
    return f'<figure class="worked"><figcaption>自绘解题图</figcaption>{picture}</figure>'


def _pictures(passage, names):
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
            result.append(_raster(doc.read(member), passage.location + " · " + name))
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
