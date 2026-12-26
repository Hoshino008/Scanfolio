"""Run one stage off the DSH tool-call thread; status.json is the commit point."""

import hashlib, sys, traceback, json, os, shutil, contextlib, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from api import (HOME, HERE, book, source, status, save, load, require, setting,
                 checked_plan, queue_snapshot, busy)


def log_line(d, message):
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with (d / "run.log").open("a", encoding="utf-8") as log:
            log.write(f"[{ts}] {message}\n")
    except OSError:
        pass


def fingerprint(im):
    h = hashlib.sha256(str(im.size).encode())
    h.update(im.tobytes())
    return h.hexdigest()


def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def render(pg, dpi):
    from PIL import Image
    import pymupdf as pdf

    require(
        pg.rect.width * pg.rect.height * (dpi / 72) ** 2 < 32_000_000
        and max(pg.rect.width, pg.rect.height) * dpi / 72 < 14000,
        "单页过大，请降低 dpi 或先拆页",
    )
    pix = pg.get_pixmap(dpi=dpi, colorspace=pdf.csRGB, alpha=False, annots=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def signature(im):
    import numpy as np
    from PIL import Image

    data = np.asarray(im.convert("L").resize((17, 16), Image.Resampling.LANCZOS))
    return int.from_bytes(np.packbits(data[:, 1:] > data[:, :-1]).tobytes(), "big")


class Paused(Exception):
    pass


def checkpoint(d, phase, **info):
    if (d / "pause").exists():
        if phase in ("queued", "starting"):
            info.update(page=0, paused_before_start=True)
        status(d, "paused", at=phase, next="scan_resume", **info)
        raise Paused()
    status(d, phase, **info)


def atomic_image(img, dest, fmt, **settings):
    tmp = dest.with_suffix(".tmp")
    img.save(tmp, format=fmt, **settings)
    os.replace(tmp, dest)


class Warnings:
    """Keep tool output bounded while also providing grouped summaries."""
    def __init__(self):
        self.first = []
        self.count = 0
        self.by_type = {}

    def record(self, p, page_num=None):
        from text_layer import page_warnings
        p["warnings"] = page_warnings(p["blocks"])
        if p["warnings"]:
            self.count += 1
            for msg in p["warnings"]:
                self.by_type.setdefault(msg, []).append(page_num or p.get("original"))
            if len(self.first) < 20:
                self.first.append(dict(source=p["source"], original=p["original"],
                                       messages=p["warnings"]))

    def fields(self):
        summary = [
            dict(message=msg, count=len(pgs), pages=pgs[:20])
            for msg, pgs in sorted(self.by_type.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        return dict(warning_count=self.count, warning_summary=summary, warnings=self.first)


def should_auto_index(req, pages):
    review_mode = req.get("review_mode", "auto")
    if review_mode == "review":
        return False
    if review_mode == "skip":
        return True
    cfg = setting()
    if cfg.get("auto_index") is True:
        return True
    if review_mode == "auto" and cfg.get("auto_index_native", True) is True:
        # Pure direct-text documents or trusted native PDF jobs skip manual layout review.
        if all(p.get("source_kind") == "text_doc" or p.get("native_direct") for p in pages):
            return True
    return False


def _save_preview(im, dest):
    thumb = im.copy()
    thumb.thumbnail((1350, 1850))
    atomic_image(thumb, dest, "JPEG", quality=85)


def prepare(d):
    import pymupdf as pdf
    from inputs import input_kind
    from models import detect
    from text_layer import extract_native_page, raw_native_chars
    from documents import load_image_pages, parse_text_document, render_text_preview

    req = load(d / "request.json")
    dpi = req["dpi"]
    text_mode = req.get("text_mode", "auto")
    cache = d / "work"
    cache.mkdir(exist_ok=True)
    reused = 0
    warnings = Warnings()
    (d / "previews").mkdir(exist_ok=True)
    files, seen, signatures, pages, duplicates, near = {}, {}, [], [], [], []

    log_line(d, f"prepare start files={len(req['files'])} dpi={dpi} text_mode={text_mode} review_mode={req.get('review_mode','auto')}")

    for ix, f in enumerate(req["files"], 1):
        path = source(f)
        kind = input_kind(path)
        key = file_hash(path)
        if "digests" in req:
            require(key == req["digests"][ix - 1], "输入文件已改变，请还原或创建新任务")
        if key in files:
            duplicates.append(dict(file=f, duplicate_of=files[key]))
            continue
        files[key] = f

        if kind == "text_doc":
            parsed_pages = parse_text_document(path)
            started = time.time()
            for n, pg_data in enumerate(parsed_pages, 1):
                checkpoint(
                    d, "layout", file=f, reused_layout=reused,
                    file_number=ix, file_count=len(req["files"]),
                    page=n, total=len(parsed_pages), phase_start=started,
                    **warnings.fields(),
                )
                txt_joined = "\n".join(b.get("text", "") for b in pg_data["blocks"])
                digest = hashlib.sha256(f"{f}:{n}:{txt_joined}".encode("utf-8")).hexdigest()
                if digest in seen:
                    duplicates.append(dict(file=f, original=n, duplicate_of=seen[digest]))
                    continue
                ident = "p%05d" % (len(pages) + 1)
                seen[digest] = ident
                preview = "previews/" + ident + ".jpg"
                im_prev = render_text_preview(pg_data, Path(f).name)
                atomic_image(im_prev, d / preview, "JPEG", quality=82)
                nchars = sum(1 for c in txt_joined if not c.isspace())
                entry = dict(
                    id=ident,
                    source=f,
                    source_kind="text_doc",
                    original=n,
                    size=list(im_prev.size),
                    points=[595.28, 841.89],
                    sha256=digest,
                    preview=preview,
                    heading=pg_data.get("heading") or "",
                    item_id=pg_data.get("item_id"),
                    native_chars=nchars,
                    native_direct=True,
                    blocks=pg_data["blocks"],
                )
                pages.append(entry)
                warnings.record(pages[-1], len(pages))
            continue

        if kind == "image":
            img_pages = list(load_image_pages(path))
            started = time.time()
            for n, im, pts_w, pts_h in img_pages:
                checkpoint(
                    d, "layout", file=f, reused_layout=reused,
                    file_number=ix, file_count=len(req["files"]),
                    page=n, total=len(img_pages), phase_start=started,
                    **warnings.fields(),
                )
                digest = fingerprint(im)
                if digest in seen:
                    duplicates.append(dict(file=f, original=n, duplicate_of=seen[digest]))
                    continue
                ident = "p%05d" % (len(pages) + 1)
                seen[digest] = ident
                sig = signature(im)
                best = (
                    min(((sig ^ old).bit_count(), pid) for old, pid in signatures)
                    if signatures
                    else None
                )
                if best and best[0] <= 14:
                    near.append(dict(id=ident, similar_to=best[1], distance=best[0]))
                signatures.append((sig, ident))
                preview = "previews/" + ident + ".jpg"
                cached = cache / f"layout-{ix}-{n}.json"
                rec = load(cached) if cached.exists() else {}
                hit = (
                    rec.get("file") == key
                    and rec.get("preview") == preview
                    and (d / preview).is_file()
                )
                if hit:
                    blocks = rec["blocks"]
                    size = rec["size"]
                    reused += 1
                else:
                    blocks = detect(im, first_page=(n == 1), image_input=True)
                    size = list(im.size)
                    _save_preview(im, d / preview)
                    save(cached, dict(file=key, dpi=dpi, digest=digest, sig=sig,
                                      blocks=blocks, size=size, preview=preview))
                pages.append(dict(
                    id=ident,
                    source=f,
                    source_kind="image",
                    original=n,
                    size=size,
                    points=[pts_w, pts_h],
                    sha256=digest,
                    preview=preview,
                    native_chars=0,
                    blocks=blocks,
                ))
                warnings.record(pages[-1], len(pages))
            continue

        # PDF input
        with pdf.open(path) as doc:
            require(doc.is_pdf and not doc.needs_pass, "仅处理未加密或已解锁的 PDF")
            started = time.time()
            for n, pg in enumerate(doc, 1):
                checkpoint(
                    d, "layout", file=f, reused_layout=reused,
                    file_number=ix, file_count=len(req["files"]),
                    page=n, total=len(doc), phase_start=started,
                    **warnings.fields(),
                )
                # Fast trusted native path: skips visual layout ONNX on digital PDF pages!
                if text_mode == "native":
                    preview_dpi = min(dpi, 130)
                    im_prev = render(pg, preview_dpi)
                    nblocks, nchars = extract_native_page(pg, dpi, im=im_prev, image_dpi=preview_dpi)
                    if nchars >= 4 and any(b["kind"] == "text" for b in nblocks):
                        # Hash the full preview and text, independent of file and source page.
                        txt_sig = "\n".join(b["text"] for b in nblocks if b["kind"] == "text")
                        digest = hashlib.sha256((fingerprint(im_prev) + txt_sig).encode()).hexdigest()
                        if digest in seen:
                            duplicates.append(dict(file=f, original=n, duplicate_of=seen[digest]))
                            continue
                        ident = "p%05d" % (len(pages) + 1)
                        seen[digest] = ident
                        sig = signature(im_prev)
                        best = (
                            min(((sig ^ old).bit_count(), pid) for old, pid in signatures)
                            if signatures
                            else None
                        )
                        if best and best[0] <= 14:
                            near.append(dict(id=ident, similar_to=best[1], distance=best[0]))
                        signatures.append((sig, ident))
                        preview = "previews/" + ident + ".jpg"
                        _save_preview(im_prev, d / preview)
                        transform = pdf.Matrix(dpi / 72, dpi / 72)
                        pr = pg.rect * transform
                        size = [max(1, int(round(pr.width))), max(1, int(round(pr.height)))]
                        pages.append(dict(
                            id=ident,
                            source=f,
                            source_kind="pdf",
                            original=n,
                            size=size,
                            points=[pg.rect.width, pg.rect.height],
                            sha256=digest,
                            preview=preview,
                            native_chars=nchars,
                            native_direct=True,
                            blocks=nblocks,
                        ))
                        warnings.record(pages[-1], len(pages))
                        continue

                # Standard layout-detected PDF path (auto / ocr / scanned page fallback in native mode)
                cached = cache / f"layout-{ix}-{n}.json"
                rec = load(cached) if cached.exists() else {}
                hit = (
                    rec.get("file") == key
                    and rec.get("dpi") == dpi
                    and (not rec.get("preview") or (d / rec["preview"]).is_file())
                )
                im = None
                if hit:
                    digest = rec["digest"]
                    reused += 1
                else:
                    im = render(pg, dpi)
                    digest = fingerprint(im)
                if digest in seen:
                    if not hit:
                        save(cached, dict(file=key, dpi=dpi, digest=digest))
                    duplicates.append(dict(file=f, original=n, duplicate_of=seen[digest]))
                    continue
                ident = "p%05d" % (len(pages) + 1)
                seen[digest] = ident
                if hit and "sig" not in rec:
                    im = render(pg, dpi)
                    hit = False
                sig = rec["sig"] if hit else signature(im)
                best = (
                    min(((sig ^ old).bit_count(), pid) for old, pid in signatures)
                    if signatures
                    else None
                )
                if best and best[0] <= 14:
                    near.append(dict(id=ident, similar_to=best[1], distance=best[0]))
                signatures.append((sig, ident))
                preview = "previews/" + ident + ".jpg"
                if hit and rec["preview"] == preview:
                    blocks = rec["blocks"]
                    size = rec["size"]
                    nchars = rec.get("native_chars", 0)
                else:
                    if im is None:
                        im = render(pg, dpi)
                    blocks = detect(im, first_page=(n == 1))
                    size = list(im.size)
                    nchars = raw_native_chars(pg, dpi, im=im)
                    _save_preview(im, d / preview)
                    save(cached, dict(
                        file=key, dpi=dpi, digest=digest, sig=sig,
                        blocks=blocks, size=size, preview=preview, native_chars=nchars,
                    ))
                pages.append(dict(
                    id=ident,
                    source=f,
                    source_kind="pdf",
                    original=n,
                    size=size,
                    points=[pg.rect.width, pg.rect.height],
                    sha256=digest,
                    preview=preview,
                    native_chars=nchars,
                    blocks=blocks,
                ))
                warnings.record(pages[-1], len(pages))

    require(pages, "没有可用页面")
    data = dict(
        job=d.name,
        dpi=dpi,
        pages=pages,
        files=files,
        duplicates=duplicates,
        near=near,
        reviewed=False,
        reused_layout=reused,
    )
    save(d / "layout.json", data)
    safe = (
        json.dumps(data, ensure_ascii=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    html = (HERE / "review.html").read_text(encoding="utf8").replace("__DATA__", safe)
    (d / "review.html").write_text(html, encoding="utf8")
    log_line(d, f"prepare done pages={len(pages)} removed={len(duplicates)} warnings={warnings.count}")

    if should_auto_index(req, pages):
        save(d / "plan.json", checked_plan(d, allow_auto=True))
        return True
    show_review(d, data, reused, warnings)
    return False


def show_review(d, data, reused=0, warnings=None):
    if warnings is None:
        warnings = Warnings()
        for idx, p in enumerate(data["pages"], 1):
            warnings.record(p, idx)
    status(
        d,
        "review",
        pages=len(data["pages"]),
        removed=len(data["duplicates"]),
        near=len(data["near"]),
        reused_layout=reused,
        review=str(d / "review.html"),
        save_as=str(d / ("review-" + d.name + ".json")),
        next="请用户校对后导出 JSON，再调用 scan_index（或使用 review_mode='skip' 单任务跳过校对）",
        **warnings.fields(),
    )


def _crop_assets(im, blocks, d):
    for b in blocks:
        if b["kind"] == "text":
            continue
        x0, y0, x1, y1 = b["box"]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(im.width, x1), min(im.height, y1)
        if x1 <= x0 or y1 <= y0:
            continue
        patch = im.crop((x0, y0, x1, y1))
        key = fingerprint(patch)
        name = b["kind"] + "s/" + key + ".png"
        if not (d / name).exists():
            atomic_image(patch, d / name, "PNG")
        b["asset"] = name


def extract(im, p, d, pg, dpi, lang, mode):
    from models import masked_text, recognize_with_score
    from text_layer import native_text

    source_kind = p.get("source_kind", "pdf")
    blocks = p["blocks"]

    if source_kind == "text_doc":
        nchars = sum(
            sum(1 for c in b.get("text", "") if not c.isspace())
            for b in blocks if b["kind"] == "text"
        )
        raw = max(p.get("native_chars", 0), nchars)
        p["coverage"] = dict(
            native_chars=raw, indexed_chars=nchars, excluded_chars=raw - nchars,
            coverage_ratio=round(nchars / raw, 4) if raw else None, excluded_by_formula=0, excluded_by_image=0, excluded_outside=0,
        )
        return

    if p.get("native_direct") and source_kind == "pdf":
        if im is not None and any(b["kind"] != "text" for b in blocks):
            _crop_assets(im, blocks, d)
        indexed_chars = sum(
            sum(1 for c in b.get("text", "") if not c.isspace())
            for b in blocks if b["kind"] == "text"
        )
        raw_c = max(p.get("native_chars", 0), indexed_chars)
        p["coverage"] = dict(
            native_chars=raw_c,
            indexed_chars=indexed_chars,
            excluded_chars=max(0, raw_c - indexed_chars),
            coverage_ratio=round(indexed_chars / raw_c, 4) if raw_c else 1.0,
            excluded_by_formula=0,
            excluded_by_image=0,
            excluded_outside=0,
        )
        return

    _crop_assets(im, blocks, d)
    native = {}
    diag = {}
    if source_kind == "pdf" and pg is not None and mode in ("auto", "native"):
        try:
            native = native_text(pg, blocks, dpi, im=im, diagnostics=diag)
        except (RuntimeError, ValueError, OverflowError) as exc:
            print("文字层不可用，回退到遮罩 OCR", exc, file=sys.stderr)
    masked_text(im, blocks, lang=lang, native=native)

    # Multimodal image rescue: screenshots/slides/banners often have lines missed by A4-trained
    # layout detection. Run formula-masked full-image OCR when it recovers significantly more text,
    # while still preserving the original image asset when pure visual.
    if source_kind == "image" and not p.get("manual_layout"):
        boxed_chars = sum(
            sum(1 for c in b.get("text", "") if not c.isspace())
            for b in blocks if b["kind"] == "text"
        )
        canvas = im.copy()
        for area in blocks:
            if area["kind"] == "formula":
                canvas.paste((255, 255, 255), tuple(area["box"]))
        full_txt, full_conf = recognize_with_score(canvas, lang)
        full_chars = sum(1 for c in full_txt if not c.isspace())
        if full_chars >= 2 and (boxed_chars == 0 or full_chars > boxed_chars * 1.15):
            # Replace partial layout-box text with complete formula-masked full-image OCR
            blocks[:] = [b for b in blocks if b["kind"] != "text"]
            blocks.insert(0, dict(
                kind="text",
                subtype="image_ocr",
                box=[0, 0, im.width, im.height],
                text=full_txt,
                method="ocr",
                confidence=full_conf,
            ))
        elif boxed_chars == 0 and full_chars < 2:
            p["image_only"] = True
        # Ensure pure image files always expose at least one retrievable image asset
        if not any(b.get("full_image") and b.get("asset") for b in blocks):
            key_full = fingerprint(im)
            name_full = "images/" + key_full + ".png"
            if not (d / name_full).exists():
                atomic_image(im, d / name_full, "PNG")
            blocks.append(dict(
                kind="image",
                box=[0, 0, im.width, im.height],
                score=1.0,
                label=14,
                full_image=True,
                non_masking=True,
                asset=name_full,
            ))

    indexed_chars = sum(
        sum(1 for c in b.get("text", "") if not c.isspace())
        for b in blocks if b["kind"] == "text"
    )
    raw_c = diag.get("raw_native_chars", p.get("native_chars", 0))
    p["coverage"] = dict(
        native_chars=raw_c,
        indexed_chars=indexed_chars,
        excluded_chars=max(0, raw_c - indexed_chars) if raw_c else 0,
        coverage_ratio=round(min(1.0, indexed_chars / raw_c), 4) if raw_c else None,
        excluded_by_formula=diag.get("excluded_by_formula", 0),
        excluded_by_image=diag.get("excluded_by_image", 0),
        excluded_outside=diag.get("excluded_outside", 0),
    )


def _page_heading_and_item(p):
    from documents import detect_item_id

    heading = (p.get("heading") or "").strip()
    item_id = p.get("item_id")
    if not heading:
        for b in p.get("blocks", ()):
            if b.get("kind") != "text" or not b.get("text"):
                continue
            first_line = b["text"].strip().splitlines()[0].strip()
            if b.get("subtype") == "heading" or (len(first_line) <= 72 and b.get("label") in (6, 17, None)):
                heading = first_line
                break
    if not item_id:
        item_id = detect_item_id(heading)
        if not item_id:
            for b in p.get("blocks", ()):
                if b.get("item_id"):
                    item_id = b["item_id"]
                    break
    return heading, item_id


def passages(p, n):
    """Structure- & heading-aware chunking. Preserves single short block verbatim for compatibility."""
    text_blocks = [b for b in p.get("blocks", ()) if b.get("kind") == "text" and (b.get("text") or "").strip()]
    if not text_blocks:
        # Pure image page: allow filename / user labels to be searchable as a lightweight image stub
        if p.get("source_kind") == "image":
            stem = Path(p.get("source", "")).stem
            lbls = " ".join(p.get("labels") or ())
            stub = f"[图片] {stem}" + (f" {lbls}" if lbls else "")
            if stub.strip():
                yield dict(
                    source=p["source"], original=p["original"], page=n,
                    text=stub.strip(), heading=stem, image_only=True,
                )
        return

    heading, item_id = _page_heading_and_item(p)
    item_id = text_blocks[0].get("item_id", item_id)
    heading = text_blocks[0].get("heading", heading)
    info = dict(source=p["source"], original=p["original"], page=n)
    if heading:
        info["heading"] = heading
    if item_id:
        info["item_id"] = item_id

    # Fast path: single short block (preserves exact text verbatim, e.g. check.py)
    if len(text_blocks) == 1 and len(text_blocks[0]["text"].strip()) <= 480:
        yield dict(**info, text=text_blocks[0]["text"].strip())
        return

    max_chars = 480
    code_max = 680
    overlap = 60

    chunks_out = []
    buf = []
    buf_len = 0
    cur_heading = heading
    cur_item = item_id

    def flush():
        nonlocal buf, buf_len
        body = "\n".join(buf).strip()
        buf = []
        buf_len = 0
        if not body:
            return
        # Inject section heading breadcrumb into continuation chunks when missing
        if chunks_out and cur_heading and cur_heading[:20] not in body[:120]:
            body = f"[{cur_heading}]\n{body}"
        row = dict(source=p["source"], original=p["original"], page=n, text=body)
        if cur_heading:
            row["heading"] = cur_heading
        if cur_item:
            row["item_id"] = cur_item
        chunks_out.append(row)

    for b in text_blocks:
        txt = b["text"].strip()
        if not txt:
            continue
        item = b.get("item_id")
        if (b.get("record_break") or b.get("subtype") == "heading"
                or (item is not None and item != cur_item)):
            flush()
            cur_heading = b.get("heading") or txt.splitlines()[0].strip()
            cur_item = item

        is_code = b.get("subtype") == "code"
        limit = code_max if is_code else max_chars
        if len(txt) <= limit:
            if buf and buf_len + len(txt) + 1 > max_chars:
                flush()
            buf.append(txt)
            buf_len += len(txt) + 1
        else:
            if buf:
                flush()
            start = 0
            while start < len(txt):
                end = min(len(txt), start + max_chars)
                if end < len(txt):
                    nl = txt.rfind("\n", start + max_chars // 2, end)
                    if nl > start:
                        end = nl
                piece = txt[start:end].strip()
                if piece:
                    if chunks_out and cur_heading and cur_heading[:20] not in piece[:120]:
                        piece = f"[{cur_heading}]\n{piece}"
                    row = dict(source=p["source"], original=p["original"], page=n, text=piece)
                    if cur_heading:
                        row["heading"] = cur_heading
                    if cur_item:
                        row["item_id"] = cur_item
                    chunks_out.append(row)
                if end == len(txt):
                    break
                start = max(start + 1, end - overlap)
    flush()
    yield from chunks_out


def compute_book_coverage(pages):
    total_native = 0
    total_indexed = 0
    comparable = ocr_chars = unknown_pages = 0
    total_excluded = 0
    indexed_pages = 0
    empty_pages = []
    image_only_pages = []
    gap_pages = []

    for n, p in enumerate(pages, 1):
        cov = p.get("coverage") or {}
        nc = int(cov.get("native_chars", p.get("native_chars", 0)) or 0)
        ic = int(cov.get("indexed_chars", 0) or 0)
        if not cov:
            ic = sum(
                sum(1 for c in b.get("text", "") if not c.isspace())
                for b in p.get("blocks", ()) if b.get("kind") == "text"
            )
        ec = max(0, nc - ic) if nc else 0
        comparable += min(ic, nc)
        if not nc:
            if not cov and "native_chars" not in p:
                unknown_pages += 1
            else:
                ocr_chars += ic
        total_native += nc
        total_indexed += ic
        total_excluded += ec
        if ic > 0:
            indexed_pages += 1
        elif p.get("image_only") or (p.get("source_kind") == "image" and any(b.get("full_image") for b in p.get("blocks", ()))):
            image_only_pages.append(n)
        else:
            empty_pages.append(n)
        # Flag as gap page if significant native text exists yet coverage collapsed
        if nc >= 25 and (ic == 0 or (ic / nc) < 0.45):
            gap_pages.append(dict(
                page=n, source=p["source"], original=p["original"],
                native_chars=nc, indexed_chars=ic,
                coverage_ratio=round(ic / nc, 3),
                excluded_by_formula=cov.get("excluded_by_formula", 0),
                excluded_by_image=cov.get("excluded_by_image", 0),
                excluded_outside=cov.get("excluded_outside", 0),
            ))

    ratio = round(comparable / total_native, 4) if total_native else None
    return dict(
        ocr_only_chars=ocr_chars,
        unknown_pages=unknown_pages,
        total_pages=len(pages),
        indexed_pages=indexed_pages,
        empty_text_pages=len(empty_pages),
        image_only_pages=len(image_only_pages),
        native_chars=total_native,
        indexed_chars=total_indexed,
        excluded_chars=total_excluded,
        coverage_ratio=ratio,
        gap_count=len(gap_pages),
        gap_pages=gap_pages[:50],
    )


def _build_ordered_pdf(d, pages, cache, warnings):
    """Build ordered.pdf preserving native PDF vector pages (avoiding 40x JPEG bloat)."""
    import pymupdf as pdf
    from documents import load_image_pages

    tmp = cache / "ordered.pdf"
    started = time.time()
    open_pdfs = {}
    img_cache = {}
    try:
        with pdf.open() as out:
            for n, p in enumerate(pages, 1):
                if n % 25 == 0:
                    checkpoint(d, "publishing", page=n, total=len(pages),
                               phase_start=started, **warnings.fields())
                sk = p.get("source_kind", "pdf")
                f = p["source"]
                if sk == "pdf":
                    if f not in open_pdfs:
                        open_pdfs[f] = pdf.open(source(f))
                    src_doc = open_pdfs[f]
                    orig = p["original"] - 1
                    out.insert_pdf(src_doc, from_page=orig, to_page=orig)
                elif sk == "image":
                    w, h = p.get("points") or [595.28, 841.89]
                    page = out.new_page(width=w, height=h)
                    jpg = cache / f"page-{n}.jpg"
                    if jpg.is_file():
                        page.insert_image(page.rect, filename=str(jpg))
                    else:
                        if f not in img_cache:
                            img_cache[f] = {idx: im for idx, im, _, _ in load_image_pages(source(f))}
                        im = img_cache[f][p["original"]]
                        atomic_image(im, jpg, "JPEG", quality=92, subsampling=0)
                        page.insert_image(page.rect, filename=str(jpg))
                else:
                    # text_doc: insert compact preview card (keeps ordered.pdf lightweight)
                    w, h = p.get("points") or [595.28, 841.89]
                    page = out.new_page(width=w, height=h)
                    prev = d / p["preview"]
                    if prev.is_file():
                        page.insert_image(page.rect, filename=str(prev))
            out.save(tmp, deflate=True, garbage=3)
    finally:
        for doc in open_pdfs.values():
            doc.close()
    os.replace(tmp, d / "ordered.pdf")


def index(d):
    import numpy as np
    import pymupdf as pdf
    from models import vectors
    from publication import publish
    from retrieval import connect, ensure_book, make_ann
    from inputs import language
    from documents import load_image_pages

    data = load(d / "plan.json")
    request = load(d / "request.json")
    if not (data.get("reviewed") or data.get("skip_review") or should_auto_index(request, data["pages"])):
        show_review(d, load(d / "layout.json"))
        return

    pages = data["pages"]
    cache = d / "work"
    for folder in ["formulas", "images", "work"]:
        (d / folder).mkdir(exist_ok=True)
    chunks = []
    counts = {"formula": 0, "image": 0}
    empty = []
    lang = language(request.get("ocr_lang", "auto"))
    mode = request.get("text_mode", "auto")
    lightweight = request.get("lightweight") is True
    ocr = lang if lang != "zh_en" else "RapidOCR 3.10.1 PP-OCRv6 small"
    marker = hashlib.sha256((file_hash(d / "plan.json") + ocr + "/" + mode + "/2.2.1").encode()).hexdigest()
    warnings = Warnings()
    methods = dict(text_layer=0, direct_text=0, ocr=0, empty=0)
    verified = set()
    reused = 0
    current = doc = None
    img_frames = {}
    started = time.time()
    log_line(d, f"index start pages={len(pages)} mode={mode} lang={lang} lightweight={lightweight}")

    try:
        for n, p in enumerate(pages, 1):
            checkpoint(d, "ocr", page=n, total=len(pages), reused_ocr=reused,
                       phase_start=started, text_blocks=methods, **warnings.fields())
            if data.get("reviewed"):
                p["manual_layout"] = True
            f = p["source"]
            sk = p.get("source_kind", "pdf")
            if f not in verified:
                require(
                    data["files"].get(file_hash(source(f))) == f,
                    "源文档已改变，停止恢复。请还原源文件或创建新任务",
                )
                verified.add(f)
            info = cache / f"ocr-{n}.json"
            rec = load(info) if info.exists() else {}
            if (
                rec.get("key") == marker
                and all((d / b["asset"]).is_file() for b in rec["blocks"] if "asset" in b)
            ):
                p["blocks"] = rec["blocks"]
                p["points"] = rec["points"]
                if "coverage" in rec:
                    p["coverage"] = rec["coverage"]
                if "image_only" in rec:
                    p["image_only"] = rec["image_only"]
                reused += 1
            else:
                if sk == "text_doc":
                    p.setdefault("points", [595.28, 841.89])
                    extract(None, p, d, None, data["dpi"], lang, mode)
                elif sk == "image":
                    if f not in img_frames:
                        img_frames[f] = {idx: (im, pw, ph) for idx, im, pw, ph in load_image_pages(source(f))}
                    im, pw, ph = img_frames[f][p["original"]]
                    p["points"] = [pw, ph]
                    extract(im, p, d, None, data["dpi"], lang, mode)
                    if not lightweight:
                        atomic_image(im, cache / f"page-{n}.jpg", "JPEG", quality=92, subsampling=0)
                else:
                    if current != f:
                        if doc:
                            doc.close()
                        doc = pdf.open(source(f))
                        current = f
                    pg = doc[p["original"] - 1]
                    p["points"] = [pg.rect.width, pg.rect.height]
                    if p.get("native_direct"):
                        need_render = any(b["kind"] != "text" for b in p["blocks"])
                        im = render(pg, data["dpi"]) if need_render else None
                        extract(im, p, d, pg, data["dpi"], lang, mode)
                    else:
                        im = render(pg, data["dpi"])
                        require(fingerprint(im) == p["sha256"], "源页像素不一致，请重新分析")
                        extract(im, p, d, pg, data["dpi"], lang, mode)
                save(info, dict(
                    key=marker, blocks=p["blocks"], points=p["points"],
                    coverage=p.get("coverage"), image_only=p.get("image_only", False),
                ))
            for b in p["blocks"]:
                if b["kind"] in counts:
                    counts[b["kind"]] += 1
                else:
                    m = b.get("method", "empty")
                    methods[m] = methods.get(m, 0) + 1
            warnings.record(p, n)
            rows = list(passages(p, n))
            chunks.extend(rows)
            if not rows:
                empty.append(n)
    finally:
        if doc:
            doc.close()

    coverage = compute_book_coverage(pages)
    data.update(
        model="multilingual-e5-small/int8",
        dimension=384,
        empty_text_pages=empty,
        ocr=ocr,
        ocr_lang=lang,
        text_mode=mode,
        text_blocks=methods,
        coverage=coverage,
        tags=request.get("tags", []),
        default_searchable=request.get("default_searchable", True),
        linked_jobs=request.get("linked_jobs", []),
    )
    matrix = np.empty((len(chunks), 384), np.float32)
    reused_vec = 0
    started = time.time()
    for i in range(0, len(chunks), 8):
        checkpoint(
            d, "embedding", done=i, total=len(chunks),
            reused_vectors=reused_vec, reused_ocr=reused,
            phase_start=started, **warnings.fields(),
        )
        texts = [r["text"] for r in chunks[i : i + 8]]
        tag = hashlib.sha256(json.dumps(texts).encode()).hexdigest()
        batch = cache / f"e5-{tag}.npy"
        if batch.is_file():
            matrix[i : i + 8] = np.load(batch, allow_pickle=False)
            reused_vec += len(texts)
        else:
            matrix[i : i + 8] = vectors(texts)
            tmp = batch.with_suffix(".tmp")
            with tmp.open("wb") as stream:
                np.save(stream, matrix[i : i + 8], allow_pickle=False)
            os.replace(tmp, batch)

    checkpoint(d, "publishing", page=0, pages=len(pages), **warnings.fields())
    pdf_out = None
    if not lightweight:
        _build_ordered_pdf(d, pages, cache, warnings)
        pdf_out = str(d / "ordered.pdf")
    elif (d / "ordered.pdf").exists():
        (d / "ordered.pdf").unlink(missing_ok=True)

    save(d / "manifest.json", data)
    save(d / "chunks.json", chunks)
    np.save(cache / "vectors.npy", matrix, allow_pickle=False)
    os.replace(cache / "vectors.npy", d / "vectors.npy")
    method = make_ann(d, matrix)
    with contextlib.closing(connect()) as db:
        ensure_book(db, d)
    publish(d, data)

    final_state = "ready_with_gaps" if coverage["gap_count"] > 0 else "ready"
    status(
        d,
        final_state,
        pages=len(pages),
        removed=len(data["duplicates"]),
        near=len(data["near"]),
        reviewed=data["reviewed"],
        chunks=len(chunks),
        empty_text_count=len(empty),
        empty_first=empty[:25],
        pdf=pdf_out,
        reader=str(d / "read.html"),
        manifest=str(d / "manifest.json"),
        vector_backend=method,
        reused_layout=data.get("reused_layout", 0),
        reused_ocr=reused,
        reused_vectors=reused_vec,
        text_blocks=methods,
        coverage=coverage,
        tags=data["tags"],
        default_searchable=data["default_searchable"],
        linked_jobs=data["linked_jobs"],
        **warnings.fields(),
        **counts,
    )
    log_line(
        d,
        f"index done state={final_state} chunks={len(chunks)} coverage={coverage['coverage_ratio']} "
        f"gaps={coverage['gap_count']} warnings={warnings.count}",
    )
    shutil.rmtree(cache, ignore_errors=True)


def reindex_pages(d, page_numbers, mode="native"):
    """Re-extract and re-embed ONLY specified pages in a ready book, reusing all other vectors."""
    import numpy as np
    import pymupdf as pdf
    from models import detect, vectors
    from publication import publish
    from retrieval import make_ann
    from text_layer import extract_native_page, raw_native_chars
    from inputs import language
    from documents import load_image_pages, parse_text_document

    manifest = load(d / "manifest.json")
    request = load(d / "request.json")
    old_chunks = load(d / "chunks.json")
    old_vecs = np.load(d / "vectors.npy", allow_pickle=False)
    pages = manifest["pages"]
    targets = sorted(set(page_numbers))
    require(all(1 <= pno <= len(pages) for pno in targets), "页码超出范围")

    # Validate all sources before changing even the first target.
    paths = {pages[i - 1]["source"]: source(pages[i - 1]["source"]) for i in targets}

    def verify_sources():
        for name, path in paths.items():
            require(manifest.get("files", {}).get(file_hash(path)) == name,
                    "源文件已改变或无法验证，保留原书。请使用 fresh=true 新建任务")

    verify_sources()
    lang = language(request.get("ocr_lang", "auto"))
    dpi = manifest.get("dpi", request.get("dpi", 200))
    for folder in ("formulas", "images"):
        (d / folder).mkdir(exist_ok=True)

    # Map existing chunk text -> vector row for zero-cost reuse of unchanged pages
    vec_cache = {}
    if len(old_chunks) == len(old_vecs):
        for row, vec in zip(old_chunks, old_vecs):
            vec_cache[row["text"]] = vec

    log_line(d, f"reindex start pages={targets} text_mode={mode}")
    open_pdfs = {}
    img_cache = {}
    try:
        for pno in targets:
            p = pages[pno - 1]
            f = p["source"]
            sk = p.get("source_kind", "pdf")
            path = paths[f]
            if manifest.get("reviewed"):
                # A reviewed page is authoritative. Never infer replacement regions
                # or run full-image rescue outside the user's selection.
                p["manual_layout"] = True
                if sk == "text_doc" or p.get("native_direct"):
                    continue
                if sk == "image":
                    im = next(im for idx, im, _, _ in load_image_pages(path) if idx == p["original"])
                    extract(im, p, d, None, dpi, lang, mode)
                else:
                    if f not in open_pdfs:
                        open_pdfs[f] = pdf.open(path)
                    pg = open_pdfs[f][p["original"] - 1]
                    im = render(pg, dpi)
                    p["native_chars"] = raw_native_chars(pg, dpi, im=im)
                    extract(im, p, d, pg, dpi, lang, mode)
                continue
            if sk == "text_doc":
                doc_pages = parse_text_document(path)
                if 1 <= p["original"] <= len(doc_pages):
                    p["blocks"] = doc_pages[p["original"] - 1]["blocks"]
                extract(None, p, d, None, dpi, lang, mode)
            elif sk == "image":
                if f not in img_cache:
                    img_cache[f] = {idx: (im, pw, ph) for idx, im, pw, ph in load_image_pages(path)}
                im, pw, ph = img_cache[f][p["original"]]
                p["blocks"] = detect(im, first_page=(p["original"] == 1), image_input=True)
                p["points"] = [pw, ph]
                p.pop("image_only", None)
                extract(im, p, d, None, dpi, lang, mode)
            else:
                if f not in open_pdfs:
                    open_pdfs[f] = pdf.open(path)
                pg = open_pdfs[f][p["original"] - 1]
                p["points"] = [pg.rect.width, pg.rect.height]
                if mode == "native":
                    preview_dpi = min(dpi, 130)
                    nblocks, nchars = extract_native_page(
                        pg, dpi, im=render(pg, preview_dpi), image_dpi=preview_dpi)
                    if nchars >= 4 and any(b["kind"] == "text" for b in nblocks):
                        p["blocks"] = nblocks
                        p["native_chars"] = nchars
                        p["native_direct"] = True
                        im = render(pg, dpi) if any(b["kind"] != "text" for b in nblocks) else None
                        extract(im, p, d, pg, dpi, lang, "native")
                        continue
                im = render(pg, dpi)
                p["native_direct"] = False
                p["blocks"] = detect(im, first_page=(p["original"] == 1))
                p["native_chars"] = raw_native_chars(pg, dpi, im=im)
                extract(im, p, d, pg, dpi, lang, mode)
    finally:
        for doc in open_pdfs.values():
            doc.close()

    warnings = Warnings()
    counts = {"formula": 0, "image": 0}
    methods = dict(text_layer=0, direct_text=0, ocr=0, empty=0)
    chunks = []
    empty = []
    for n, p in enumerate(pages, 1):
        for b in p["blocks"]:
            if b["kind"] in counts:
                counts[b["kind"]] += 1
            else:
                m = b.get("method", "empty")
                methods[m] = methods.get(m, 0) + 1
        warnings.record(p, n)
        rows = list(passages(p, n))
        chunks.extend(rows)
        if not rows:
            empty.append(n)

    matrix = np.empty((len(chunks), 384), np.float32)
    need_embed = []
    for idx, r in enumerate(chunks):
        cached_v = vec_cache.get(r["text"])
        if cached_v is not None:
            matrix[idx] = cached_v
        else:
            need_embed.append(idx)
    for i in range(0, len(need_embed), 8):
        idxs = need_embed[i : i + 8]
        embs = vectors([chunks[k]["text"] for k in idxs])
        for k, emb in zip(idxs, embs):
            matrix[k] = emb

    coverage = compute_book_coverage(pages)
    manifest["empty_text_pages"] = empty
    manifest["text_blocks"] = methods
    manifest["coverage"] = coverage
    verify_sources()
    from revisions import commit
    import tempfile
    with tempfile.TemporaryDirectory(dir=d, prefix=".reindex-") as temp:
        stage = Path(temp)
        save(stage / "manifest.json", manifest)
        save(stage / "chunks.json", chunks)
        np.save(stage / "vectors.npy", matrix, allow_pickle=False)
        method = make_ann(stage, matrix)
        publish(d, manifest, output=stage)

        final_state = "ready_with_gaps" if coverage["gap_count"] > 0 else "ready"
        prev_st = load(d / "status.json")
        status(
            stage,
            final_state,
            job_id=d.name,
            pages=len(pages),
            removed=len(manifest.get("duplicates", ())),
            near=len(manifest.get("near", ())),
            reviewed=manifest.get("reviewed", False),
            chunks=len(chunks),
            empty_text_count=len(empty),
            empty_first=empty[:25],
            pdf=prev_st.get("pdf"),
            reader=str(d / "read.html"),
            manifest=str(d / "manifest.json"),
            vector_backend=method,
            reused_layout=manifest.get("reused_layout", 0),
            reused_ocr=0,
            reused_vectors=len(chunks) - len(need_embed),
            text_blocks=methods,
            coverage=coverage,
            tags=manifest.get("tags", []),
            default_searchable=manifest.get("default_searchable", True),
            linked_jobs=manifest.get("linked_jobs", []),
            **warnings.fields(),
            **counts,
        )
        commit(d, stage)
    log_line(d, f"reindex done pages={targets} reembedded={len(need_embed)}/{len(chunks)} state={final_state}")
    return load(d / "status.json")


def waiting_turn(d):
    rows = queue_snapshot()
    position = next((s["queue_position"] for path, s in rows if path == d), None)
    if position is None:
        return False
    return any(s.get("queue_position", position) < position and
               (time.time() - s["updated"] < 3 or busy(path))
               for path, s in rows)


def launch(d, op, token):
    from filelock import FileLock, Timeout

    with FileLock(str(d / "active.lock")):
        if load(d / "run.json")["ticket"] != token:
            return
        try:
            lock = FileLock(str(HOME / "compute.lock"))
            while True:
                if (d / "pause").exists():
                    checkpoint(d, "queued", total=load(d / "status.json").get("total"))
                try:
                    lock.acquire(timeout=0.5)
                    if waiting_turn(d):
                        lock.release()
                        time.sleep(0.15)
                        continue
                    break
                except Timeout:
                    pass
            try:
                checkpoint(d, "starting", stage=op, total=load(d / "status.json").get("total"))
                if op == "prepare":
                    if not prepare(d):
                        return
                    op = "index"
                    save(d / "run.json", dict(ticket=token, stage=op))
                    checkpoint(d, "starting", stage=op)
                index(d)
            finally:
                lock.release()
        except Paused:
            log_line(d, f"paused at stage={op}")
        except Exception as exc:
            log_line(d, f"error stage={op}: {exc}")
            traceback.print_exc()
            status(
                d,
                "error",
                stage=op,
                message=str(exc)[:800],
                log=str(d / "run.log"),
                next="scan_resume",
            )
            raise
        finally:
            (d / "pause").unlink(missing_ok=True)


if __name__ == "__main__":
    launch(book(sys.argv[1]), sys.argv[2], sys.argv[3])
