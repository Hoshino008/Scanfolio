"""PDF native text extraction, code/technical readability, and page coverage diagnostics."""
import math
import re
import unicodedata
from collections import defaultdict

import numpy as np
import pymupdf as pdf

MONO_FONT_RE = re.compile(
    r"consola|courier|mono|menlo|fira\s*code|jetbrains|source\s*code|cascadia|hack|dejavu\s*sans\s*mono|inconsolata",
    re.I,
)
CODE_HINT_RE = re.compile(
    r"(#include\b|\bint\s+main\b|\bprintf\s*\(|\bscanf\s*\(|\breturn\s+0\b|\bdef\s+\w+\(|\bfunction\s+\w+\(|\bfor\s*\(|\bwhile\s*\(|;\s*$|\{.*\})",
    re.M,
)


def intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def is_mono_font(font_name):
    return bool(font_name and MONO_FONT_RE.search(font_name))


def is_code_text(text):
    if not text:
        return False
    if CODE_HINT_RE.search(text):
        return True
    punct = sum(c in "{}()[];=<>*&%#\"'\\/+-|" for c in text)
    return len(text) >= 12 and punct >= 4 and sum(c.isalnum() for c in text) >= 4


def readable(text, *, relaxed=False):
    chars = "".join(text.split())
    if not chars or "\ufffd" in chars or "(cid:" in text.lower():
        return False
    if any(unicodedata.category(c).startswith("C") for c in chars):
        return False
    # Allow real decimals (e.g. 79.99999999999999) and short ASCII dividers (----------),
    # while still rejecting long repeated garbage runs.
    if re.search(r"(.)\1{24,}", chars) or re.search(r"(?:Ã.|Â.|â€){2,}", chars):
        return False
    threshold = 0.25 if (relaxed or is_code_text(text)) else 0.55
    return sum(c.isalnum() for c in chars) >= len(chars) * threshold


def _is_white_on_white(im, bbox_px):
    """Return True when white text sits on a bright white background (invisible spam)."""
    if im is None:
        return True
    w, h = im.size
    x0 = max(0, int(math.floor(bbox_px[0])) - 2)
    y0 = max(0, int(math.floor(bbox_px[1])) - 2)
    x1 = min(w, int(math.ceil(bbox_px[2])) + 2)
    y1 = min(h, int(math.ceil(bbox_px[3])) + 2)
    if x1 <= x0 or y1 <= y0:
        return True
    patch = np.asarray(im.crop((x0, y0, x1, y1)).convert("L"))
    # On a dark/colored badge, background pixels are significantly darker than 238.
    return float(np.percentile(patch, 25)) > 238.0


def _span_visible(span, transform, im=None):
    math_font = re.search(r"math|^cm(mi|sy|ex)|symbol", span["font"], re.I)
    term = math_font and "".join(c["c"] for c in span["chars"]).strip() in ("LU", "QR", "SVD")
    if (
        not span.get("char_flags", 0) & 24
        or span.get("alpha", 0) < 32
        or "glyphless" in span["font"].lower()
        or (math_font and not term)
    ):
        return False
    if span.get("color") == 0xFFFFFF:
        rect = pdf.Rect(span["bbox"]) * transform
        if rect.is_empty or _is_white_on_white(im, (rect.x0, rect.y0, rect.x1, rect.y1)):
            return False
    return True


def raw_native_chars(pg, dpi=200, *, im=None):
    """Count visible non-whitespace characters present in the PDF native text layer."""
    transform = pg.rotation_matrix * pdf.Matrix(dpi / 72, dpi / 72)
    raw = pg.get_text("rawdict", flags=pdf.TEXT_MEDIABOX_CLIP | pdf.TEXT_IGNORE_ACTUALTEXT)
    count = 0
    for block in raw.get("blocks", ()):
        for line in block.get("lines", ()):
            for span in line.get("spans", ()):
                if not _span_visible(span, transform, im):
                    continue
                count += sum(1 for c in span.get("chars", ()) if not c["c"].isspace())
    return count


def native_text(pg, blocks, dpi, *, im=None, diagnostics=None):
    """Return {block index: prose}. Missing entries fall through to masked OCR."""
    text_boxes = [(i, b["box"]) for i, b in enumerate(blocks) if b["kind"] == "text"]
    masks = [
        (b["kind"], b["box"])
        for b in blocks
        if b["kind"] != "text" and not b.get("non_masking")
    ]
    transform = pg.rotation_matrix * pdf.Matrix(dpi / 72, dpi / 72)
    raw = pg.get_text("rawdict", flags=pdf.TEXT_MEDIABOX_CLIP | pdf.TEXT_IGNORE_ACTUALTEXT)

    diag = dict(
        raw_native_chars=0,
        kept_chars=0,
        excluded_by_formula=0,
        excluded_by_image=0,
        excluded_outside=0,
        rejected_blocks=[],
    )
    if not text_boxes:
        for block in raw.get("blocks", ()):
            for line in block.get("lines", ()):
                for span in line.get("spans", ()):
                    if _span_visible(span, transform, im):
                        diag["raw_native_chars"] += sum(1 for c in span["chars"] if not c["c"].isspace())
        diag["excluded_outside"] = diag["raw_native_chars"]
        if diagnostics is not None:
            diagnostics.update(diag)
        return {}

    parts = defaultdict(list)
    mono_hits = defaultdict(int)
    total_hits = defaultdict(int)
    for block in raw.get("blocks", ()):
        for line in block.get("lines", ()):
            line_parts = defaultdict(list)
            for span in line.get("spans", ()):
                if not _span_visible(span, transform, im):
                    for group in line_parts.values():
                        group.append(" ")
                    continue
                mono = is_mono_font(span["font"])
                for char in span["chars"]:
                    ch = char["c"]
                    is_vis = not ch.isspace()
                    if is_vis:
                        diag["raw_native_chars"] += 1
                    rect = pdf.Rect(char["bbox"]) * transform
                    if rect.is_empty or not all(map(math.isfinite, rect)):
                        continue
                    masked_kind = next((k for k, mbox in masks if intersects(rect, mbox)), None)
                    if masked_kind is not None:
                        if is_vis:
                            if masked_kind == "formula":
                                diag["excluded_by_formula"] += 1
                            else:
                                diag["excluded_by_image"] += 1
                        for group in line_parts.values():
                            group.append(" ")
                        continue
                    x, y = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
                    placed = False
                    for i, (l, t, r, b) in text_boxes:
                        if l <= x < r and t <= y < b:
                            line_parts[i].append(ch)
                            if is_vis:
                                total_hits[i] += 1
                                if mono:
                                    mono_hits[i] += 1
                            placed = True
                            break
                    if is_vis and not placed:
                        diag["excluded_outside"] += 1
            for i, chars in line_parts.items():
                text = re.sub(r"(?:\.\s*){4,}", " ", "".join(chars)).strip()
                if text and not re.fullmatch(r"[\s=+−×÷∫∑√∂∏∞≤≥≠≈→]+", text):
                    parts[i].append(text)
    out = {}
    for i, lines in parts.items():
        text = "\n".join(lines)
        x, y, r, b = blocks[i]["box"]
        area = (r - x) * (b - y) / dpi**2
        is_code = (
            blocks[i].get("subtype") in ("code", "table")
            or (total_hits[i] > 0 and mono_hits[i] >= total_hits[i] * 0.4)
            or is_code_text(text)
        )
        min_alnum = max(2, int(area * (1.0 if is_code else 2.0)))
        if readable(text, relaxed=is_code) and sum(c.isalnum() for c in text) >= min_alnum:
            out[i] = text
            diag["kept_chars"] += sum(1 for c in text if not c.isspace())
        else:
            diag["rejected_blocks"].append(dict(block=i, reason="unreadable_or_sparse", chars=len(text)))
    if sum(c.isalnum() for text in out.values() for c in text) < 4:
        if diagnostics is not None:
            diagnostics.update(diag)
        return {}
    if diagnostics is not None:
        diagnostics.update(diag)
    return out


def extract_native_page(pg, dpi, *, im=None, image_dpi=None):
    """Trusted native PDF extractor: reads all visible text blocks without visual masking,
    and attaches embedded raster images as non-masking assets."""
    transform = pg.rotation_matrix * pdf.Matrix(dpi / 72, dpi / 72)
    visibility = pg.rotation_matrix * pdf.Matrix((image_dpi or dpi) / 72, (image_dpi or dpi) / 72)
    page_rect = pg.rect * pdf.Matrix(dpi / 72, dpi / 72)
    pw = max(1, int(round(page_rect.width)))
    ph = max(1, int(round(page_rect.height)))

    raw = pg.get_text("rawdict", flags=pdf.TEXT_MEDIABOX_CLIP | pdf.TEXT_IGNORE_ACTUALTEXT)
    blocks = []
    raw_chars = 0

    for block in raw.get("blocks", ()):
        if block.get("type", 0) != 0:
            continue
        lines_out = []
        x0, y0, x1, y1 = float("inf"), float("inf"), 0.0, 0.0
        mono_chars = 0
        vis_chars = 0
        max_font = 0.0
        for line in block.get("lines", ()):
            buf = []
            for span in line.get("spans", ()):
                if not _span_visible(span, visibility, im):
                    continue
                mono = is_mono_font(span["font"])
                max_font = max(max_font, float(span.get("size", 0)))
                for ch in span.get("chars", ()):
                    c = ch["c"]
                    rect = pdf.Rect(ch["bbox"]) * transform
                    if not rect.is_empty and all(map(math.isfinite, rect)):
                        x0 = min(x0, rect.x0)
                        y0 = min(y0, rect.y0)
                        x1 = max(x1, rect.x1)
                        y1 = max(y1, rect.y1)
                    buf.append(c)
                    if not c.isspace():
                        vis_chars += 1
                        raw_chars += 1
                        if mono:
                            mono_chars += 1
            line_txt = "".join(buf).rstrip()
            if line_txt.strip():
                lines_out.append(line_txt)
        if not lines_out:
            continue
        text = "\n".join(lines_out)
        is_code = (vis_chars > 0 and mono_chars >= vis_chars * 0.45) or is_code_text(text)
        if not readable(text, relaxed=is_code):
            continue
        bx0 = max(0, min(pw - 1, int(math.floor(x0))))
        by0 = max(0, min(ph - 1, int(math.floor(y0))))
        bx1 = max(bx0 + 1, min(pw, int(math.ceil(x1))))
        by1 = max(by0 + 1, min(ph, int(math.ceil(y1))))
        subtype = "code" if is_code else ("heading" if len(text) <= 80 and max_font >= 13.0 and "\n" not in text else "prose")
        blocks.append(dict(
            kind="text",
            subtype=subtype,
            box=[bx0, by0, bx1, by1],
            text=text,
            method="text_layer",
        ))

    # Also capture embedded raster figures on the page as non-masking image blocks.
    seen_boxes = set()
    try:
        for info in pg.get_image_info(xrefs=True):
            bbox = info.get("bbox")
            if not bbox:
                continue
            r = pdf.Rect(bbox) * transform
            ix0 = max(0, min(pw - 1, int(math.floor(r.x0))))
            iy0 = max(0, min(ph - 1, int(math.floor(r.y0))))
            ix1 = max(ix0 + 1, min(pw, int(math.ceil(r.x1))))
            iy1 = max(iy0 + 1, min(ph, int(math.ceil(r.y1))))
            if (ix1 - ix0) < 28 or (iy1 - iy0) < 28:
                continue
            # Skip full-page scanned background images when page has no text (handled by OCR fallback)
            if (ix1 - ix0) * (iy1 - iy0) >= pw * ph * 0.85 and raw_chars >= 20:
                continue
            key = (ix0 // 4, iy0 // 4, ix1 // 4, iy1 // 4)
            if key in seen_boxes:
                continue
            seen_boxes.add(key)
            blocks.append(dict(
                kind="image",
                box=[ix0, iy0, ix1, iy1],
                non_masking=True,
                embedded=True,
            ))
    except (RuntimeError, ValueError):
        pass

    blocks.sort(key=lambda b: (b["box"][1], b["box"][0]))
    return blocks, raw_chars


def page_warnings(blocks):
    warnings = []
    text = [b for b in blocks if b["kind"] == "text"]
    formulas = [b for b in blocks if b["kind"] == "formula"]
    if len(formulas) >= 4 and len(formulas) >= len(text) / 2:
        warnings.append("公式密集，请核对行内公式和编号")
    if any(intersects(f["box"], t["box"]) for f in formulas for t in text):
        warnings.append("正文与公式框重叠，请核对目录、标题和短术语")
    if any(t.get("score", 1) < 0.4 and t.get("subtype") not in ("code", "table") for t in text):
        warnings.append("首页标题可能是页眉，请核对是否保留")
    vertical = sum(b - y > 3 * (r - x) for x, y, r, b in (t["box"] for t in text))
    if vertical >= 2 and vertical >= len(text) / 2:
        warnings.append("疑似竖排，建议人工核对或将整页标为图片")
    has_full_image = any(b["kind"] == "image" and b.get("full_image") for b in blocks)
    if (not text or (all("method" in t for t in text) and not any(t.get("text") for t in text))) and not has_full_image:
        warnings.append("未检测到有效正文，请检查版面或保留整页图")
    if any(t.get("confidence", 1) < 0.65 for t in text):
        warnings.append("OCR 置信度较低，请核对语言、竖排或原图")
    return warnings


def summarize_warnings(pages):
    """Aggregate warnings by message type with counts and sample page numbers."""
    buckets = defaultdict(list)
    for idx, p in enumerate(pages, 1):
        for msg in p.get("warnings", ()):
            buckets[msg].append(idx)
    return [
        dict(message=msg, count=len(pnums), pages=pnums[:25])
        for msg, pnums in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
