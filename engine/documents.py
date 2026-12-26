"""Multimodal image loader and direct structured text document parser (MD/TXT/HTML/JSONL)."""
import json
import math
import os
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

MAX_PIXELS = 28_000_000
MAX_SIDE = 12_000
TARGET_PAGE_CHARS = 2200
ITEM_ID_RE = re.compile(r"\b(Q\d{2,5}|[A-Z]{1,4}[-_]\d{2,6}|#\d{1,6})\b")


def read_text_file(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def normalize_rgb(im):
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    w, h = im.size
    scale = 1.0
    if w * h > MAX_PIXELS:
        scale = min(scale, math.sqrt(MAX_PIXELS / (w * h)))
    if max(w, h) > MAX_SIDE:
        scale = min(scale, MAX_SIDE / max(w, h))
    if scale < 1.0:
        im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    return im


def image_page_count(path):
    with Image.open(path) as im:
        return max(1, int(getattr(im, "n_frames", 1)))


def load_image_pages(path):
    """Yield (frame_index_1based, rgb_pil_image, pts_w, pts_h)."""
    with Image.open(path) as im:
        frames = max(1, int(getattr(im, "n_frames", 1)))
        dpi_info = im.info.get("dpi")
        dpi_x = float(dpi_info[0]) if isinstance(dpi_info, (tuple, list)) and dpi_info and dpi_info[0] and 36 <= float(dpi_info[0]) <= 1200 else 150.0
        dpi_y = float(dpi_info[1]) if isinstance(dpi_info, (tuple, list)) and len(dpi_info) > 1 and dpi_info[1] and 36 <= float(dpi_info[1]) <= 1200 else dpi_x
        for frame_idx in range(frames):
            if frames > 1:
                im.seek(frame_idx)
            rgb = normalize_rgb(im.copy())
            pts_w = round(rgb.width * 72.0 / dpi_x, 2)
            pts_h = round(rgb.height * 72.0 / dpi_y, 2)
            yield frame_idx + 1, rgb, pts_w, pts_h


def detect_item_id(text):
    if not text:
        return None
    m = ITEM_ID_RE.search(text)
    return m.group(1) if m else None


def parse_markdown_blocks(text):
    """Parse Markdown keeping fenced code blocks intact (ignoring # inside code)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    heading_stack = {}
    cur_heading = ""
    cur_item = None
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_buf = []
    para_buf = []

    def flush_para():
        nonlocal para_buf
        body = "\n".join(para_buf).strip()
        para_buf = []
        if body:
            subtype = "table" if ("\n|" in body or body.startswith("|")) else "prose"
            blocks.append(dict(
                kind="text", subtype=subtype, text=body, method="direct_text",
                heading=cur_heading, item_id=cur_item or detect_item_id(body[:120]),
            ))

    for line in lines:
        stripped = line.lstrip()
        if in_fence:
            if stripped.startswith(fence_char * fence_len) and stripped.strip(fence_char).strip() == "":
                code = "\n".join(fence_buf).rstrip("\n")
                if code:
                    blocks.append(dict(
                        kind="text", subtype="code", text=code, method="direct_text",
                        heading=cur_heading, item_id=cur_item,
                    ))
                fence_buf = []
                in_fence = False
            else:
                fence_buf.append(line)
            continue

        m_fence = re.match(r"^(`{3,}|~{3,})", stripped)
        if m_fence:
            flush_para()
            tok = m_fence.group(1)
            in_fence = True
            fence_char = tok[0]
            fence_len = len(tok)
            fence_buf = []
            continue

        m_head = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if m_head:
            flush_para()
            lvl = len(m_head.group(1))
            title = m_head.group(2).strip()
            heading_stack[lvl] = title
            for k in list(heading_stack):
                if k > lvl:
                    del heading_stack[k]
            cur_heading = " / ".join(heading_stack[k] for k in sorted(heading_stack))
            cur_item = detect_item_id(title)
            blocks.append(dict(
                kind="text", subtype="heading", text=title, method="direct_text",
                heading=cur_heading, item_id=cur_item, level=lvl,
            ))
            continue

        if stripped == "" or re.fullmatch(r"[-*_]{3,}", stripped):
            flush_para()
            continue

        para_buf.append(line)

    if in_fence and fence_buf:
        code = "\n".join(fence_buf).rstrip("\n")
        if code:
            blocks.append(dict(
                kind="text", subtype="code", text=code, method="direct_text",
                heading=cur_heading, item_id=cur_item,
            ))
    flush_para()
    return blocks


class _HTMLBlockExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_pre = False
        self.cur_tag = None
        self.cur_buf = []
        self.blocks = []
        self.cur_heading = ""
        self.row_cells = None

    def _flush(self, subtype="prose", level=None):
        raw = "".join(self.cur_buf)
        self.cur_buf = []
        text = raw.strip("\n") if subtype == "code" else re.sub(r"[ \t\r\n]+", " ", raw).strip()
        if not text:
            return
        if subtype == "heading":
            self.cur_heading = text
        blk = dict(
            kind="text", subtype=subtype, text=text, method="direct_text",
            heading=self.cur_heading, item_id=detect_item_id(self.cur_heading or text[:120]),
        )
        if level:
            blk["level"] = level
        self.blocks.append(blk)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self.cur_tag = tag
        elif tag == "pre":
            self._flush()
            self.in_pre = True
            self.cur_tag = "pre"
        elif tag == "tr":
            self._flush()
            self.row_cells = []
        elif tag in ("td", "th") and self.row_cells is not None:
            self.cur_buf = []
        elif tag in ("p", "div", "li", "blockquote", "section", "article"):
            if not self.in_pre and self.row_cells is None:
                self._flush()
        elif tag == "br":
            self.cur_buf.append("\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush("heading", level=int(tag[1]))
            self.cur_tag = None
        elif tag == "pre":
            self._flush("code")
            self.in_pre = False
            self.cur_tag = None
        elif tag in ("td", "th") and self.row_cells is not None:
            cell = re.sub(r"\s+", " ", "".join(self.cur_buf)).strip()
            self.row_cells.append(cell)
            self.cur_buf = []
        elif tag == "tr" and self.row_cells is not None:
            line = " | ".join(c for c in self.row_cells if c)
            self.row_cells = None
            if line:
                self.blocks.append(dict(
                    kind="text", subtype="table", text=line, method="direct_text",
                    heading=self.cur_heading, item_id=detect_item_id(self.cur_heading or line[:120]),
                ))
        elif tag in ("p", "div", "li", "blockquote", "section", "article"):
            if not self.in_pre and self.row_cells is None:
                self._flush()

    def handle_data(self, data):
        if not self.skip_depth:
            self.cur_buf.append(data)


def parse_html_blocks(text):
    p = _HTMLBlockExtractor()
    p.feed(text)
    p._flush()
    return p.blocks


def parse_jsonl_blocks(text):
    blocks = []
    for idx, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            blocks.append(dict(
                kind="text", subtype="prose", text=s, method="direct_text",
                heading=f"Line {idx}", item_id=detect_item_id(s[:120]), record_break=True,
            ))
            continue
        if isinstance(obj, dict):
            item_id = next((str(obj[k]) for k in ("id", "item_id", "qid") if obj.get(k) not in (None, "")), None)
            title = str(obj.get("title") or obj.get("heading") or obj.get("name") or "").strip()
            heading = f"{item_id} {title}".strip() if item_id else (title or f"Record {idx}")
            parts = []
            if heading:
                parts.append(heading)
            for k, v in obj.items():
                if k in ("id", "item_id", "qid", "title", "heading", "name") or v in (None, "", [], {}):
                    continue
                if isinstance(v, (dict, list)):
                    val_str = json.dumps(v, ensure_ascii=False)
                else:
                    val_str = str(v)
                parts.append(f"{k}: {val_str}")
            body = "\n".join(parts).strip()
            if body:
                blocks.append(dict(
                    kind="text", subtype="prose", text=body, method="direct_text",
                    heading=heading, item_id=item_id or detect_item_id(body[:120]),
                    record_break=True,
                ))
        else:
            body = json.dumps(obj, ensure_ascii=False)
            blocks.append(dict(
                kind="text", subtype="prose", text=body, method="direct_text",
                heading=f"Record {idx}", item_id=None, record_break=True,
            ))
    return blocks


def parse_txt_blocks(text):
    raw_paras = re.split(r"\r?\n\s*\r?\n", text.strip())
    blocks = []
    cur_heading = ""
    for para in raw_paras:
        body = para.strip()
        if not body:
            continue
        lines = body.splitlines()
        is_heading = len(lines) == 1 and len(body) <= 80 and not body.endswith(("。", ".", ",", "，", ";", "；"))
        if is_heading:
            cur_heading = body
            subtype = "heading"
        else:
            subtype = "prose"
        blocks.append(dict(
            kind="text", subtype=subtype, text=body, method="direct_text",
            heading=cur_heading, item_id=detect_item_id(cur_heading or body[:120]),
        ))
    return blocks


def group_blocks_into_pages(blocks, max_chars=TARGET_PAGE_CHARS):
    """Group parsed blocks into browsable logical pages without splitting headings from their body."""
    if not blocks:
        return []
    pages = []
    cur = []
    cur_len = 0

    def flush():
        nonlocal cur, cur_len
        if cur:
            heading = next((b.get("heading") for b in cur if b.get("heading")), "")
            item_id = next((b.get("item_id") for b in cur if b.get("item_id")), None)
            pages.append(dict(
                original=len(pages) + 1,
                heading=heading,
                item_id=item_id,
                blocks=cur,
            ))
            cur = []
            cur_len = 0

    for b in blocks:
        blen = len(b.get("text", ""))
        is_major_heading = b.get("subtype") == "heading" and b.get("level", 3) <= 3
        is_record = b.get("record_break") is True
        if cur and (
            (is_major_heading and cur_len >= 400)
            or (is_record and cur_len + blen > max_chars)
            or (cur_len + blen > max_chars and cur_len >= 300)
        ):
            flush()
        cur.append(b)
        cur_len += blen
    flush()
    return pages


def parse_text_document(path):
    suffix = Path(path).suffix.lower()
    text = read_text_file(path)
    if suffix in (".md", ".markdown"):
        blocks = parse_markdown_blocks(text)
    elif suffix in (".html", ".htm"):
        blocks = parse_html_blocks(text)
    elif suffix == ".jsonl":
        blocks = parse_jsonl_blocks(text)
    else:
        blocks = parse_txt_blocks(text)
    return group_blocks_into_pages(blocks)


@lru_cache(4)
def _preview_font(size):
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                continue
    return ImageFont.load_default()


def render_text_preview(page_data, source_name, width=900, height=1200):
    """Render a compact, crisp preview image and populate block pixel boxes for read.html."""
    im = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    f_meta = _preview_font(16)
    f_head = _preview_font(22)
    f_body = _preview_font(17)
    f_code = _preview_font(15)

    margin_x = 46
    y = 36
    header = f"{source_name}  ·  第 {page_data['original']} 节"
    draw.text((margin_x, y), header[:72], fill=(98, 120, 115), font=f_meta)
    y += 30
    draw.line([(margin_x, y), (width - margin_x, y)], fill=(220, 228, 224), width=1)
    y += 18

    max_y = height - 42
    for b in page_data["blocks"]:
        top = min(y, max_y - 20)
        subtype = b.get("subtype", "prose")
        font = f_head if subtype == "heading" else (f_code if subtype == "code" else f_body)
        color = (20, 88, 77) if subtype == "heading" else (24, 38, 42)
        chars_per_line = 44 if subtype == "heading" else (68 if subtype == "code" else 48)
        line_h = 30 if subtype == "heading" else (21 if subtype == "code" else 24)
        wrapped = []
        for raw_line in b.get("text", "").splitlines():
            if not raw_line:
                wrapped.append("")
                continue
            for idx in range(0, len(raw_line), chars_per_line):
                wrapped.append(raw_line[idx : idx + chars_per_line])
        if y < max_y:
            if subtype == "code":
                box_h = min(max_y - y, max(28, len(wrapped) * line_h + 12))
                draw.rectangle([margin_x - 8, y - 4, width - margin_x + 8, y + box_h],
                               fill=(245, 248, 250), outline=(210, 220, 226), width=1)
                y += 4
            for wline in wrapped:
                if y + line_h > max_y:
                    draw.text((margin_x, y), "…", fill=(120, 130, 135), font=f_meta)
                    y = max_y
                    break
                draw.text((margin_x, y), wline, fill=color, font=font)
                y += line_h
            y += 10
        bottom = min(height - 10, max(top + 20, y - 4))
        b["box"] = [margin_x - 8, max(0, top - 4), width - margin_x + 8, bottom]
    return im
