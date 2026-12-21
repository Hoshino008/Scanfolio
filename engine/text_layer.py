"""PDF glyphs are untrusted. Only visible prose inside the approved layout is usable."""
import math
import re
import unicodedata
from collections import defaultdict

import pymupdf as pdf


def intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def readable(text):
    chars = "".join(text.split())
    if not chars or "\ufffd" in chars or "(cid:" in text.lower():
        return False
    if any(unicodedata.category(c).startswith("C") for c in chars):
        return False
    if re.search(r"(.)\1{9,}", chars) or re.search(r"(?:Ã.|Â.|â€){2,}", chars):
        return False
    return sum(c.isalnum() for c in chars) >= len(chars) * 0.55


def native_text(pg, blocks, dpi):
    """Return {block index: prose}. Missing entries fall through to masked OCR."""
    text_boxes = [(i, b["box"]) for i, b in enumerate(blocks) if b["kind"] == "text"]
    if not text_boxes:
        return {}
    masks = [b["box"] for b in blocks if b["kind"] != "text"]
    # Use the same rotation and DPI transform as get_pixmap, not the rounded
    # width/height of the raster. Never read an image stream or use PDF ActualText.
    transform = pg.rotation_matrix * pdf.Matrix(dpi / 72, dpi / 72)
    raw = pg.get_text("rawdict", flags=pdf.TEXT_MEDIABOX_CLIP | pdf.TEXT_IGNORE_ACTUALTEXT)
    parts = defaultdict(list)
    for block in raw["blocks"]:
        for line in block.get("lines", ()):
            line_parts = defaultdict(list)
            for span in line["spans"]:
                math_font = re.search(r"math|^cm(mi|sy|ex)|symbol", span["font"], re.I)
                # Some publishers typeset acronyms in a math font, even in prose.
                # They still go through the exact same glyph-by-glyph mask check.
                term = math_font and "".join(c["c"] for c in span["chars"]).strip() in ("LU", "QR", "SVD")
                if (not span.get("char_flags", 0) & 24 or span.get("alpha", 0) < 32
                        or span.get("color") == 0xFFFFFF or "glyphless" in span["font"].lower()
                        or (math_font and not term)):
                    for group in line_parts.values():
                        group.append(" ")
                    continue
                for char in span["chars"]:
                    rect = pdf.Rect(char["bbox"]) * transform
                    if rect.is_empty or not all(map(math.isfinite, rect)):
                        continue
                    if any(intersects(rect, mask) for mask in masks):
                        for group in line_parts.values():
                            group.append(" ")
                        continue
                    x, y = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
                    for i, (l, t, r, b) in text_boxes:
                        if l <= x < r and t <= y < b:
                            line_parts[i].append(char["c"])
                            break
            for i, chars in line_parts.items():
                text = re.sub(r"(?:\.\s*){4,}", " ", "".join(chars)).strip()
                if text and not re.fullmatch(r"[\s=+−×÷∫∑√∂∏∞≤≥≠≈→]+", text):
                    parts[i].append(text)
    out = {}
    for i, lines in parts.items():
        text = "\n".join(lines)
        x, y, r, b = blocks[i]["box"]
        area = (r - x) * (b - y) / dpi**2
        # A few native glyphs in an otherwise scanned paragraph are not a text layer.
        if readable(text) and sum(c.isalnum() for c in text) >= max(2, area * 2):
            out[i] = text
    if sum(c.isalpha() for text in out.values() for c in text) < 20:
        return {}
    return out


def page_warnings(blocks):
    warnings = []
    text = [b for b in blocks if b["kind"] == "text"]
    formulas = [b for b in blocks if b["kind"] == "formula"]
    if len(formulas) >= 4 and len(formulas) >= len(text) / 2:
        warnings.append("公式密集，请核对行内公式和编号")
    if any(intersects(f["box"], t["box"]) for f in formulas for t in text):
        warnings.append("正文与公式框重叠，请核对目录、标题和短术语")
    if any(t.get("score", 1) < 0.4 for t in text):
        warnings.append("首页标题可能是页眉，请核对是否保留")
    vertical = sum(b - y > 3 * (r - x) for x, y, r, b in (t["box"] for t in text))
    if vertical >= 2 and vertical >= len(text) / 2:
        warnings.append("疑似竖排，建议人工核对或将整页标为图片")
    if not text or (all("method" in t for t in text) and not any(t.get("text") for t in text)):
        warnings.append("未检测到有效正文，请检查版面或保留整页图")
    if any(t.get("confidence", 1) < 0.65 for t in text):
        warnings.append("OCR 置信度较低，请核对语言、竖排或原图")
    return warnings
