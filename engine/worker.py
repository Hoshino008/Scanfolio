"""Run one stage off the DSH tool-call thread; status.json is the commit point."""

import hashlib, sys, traceback, json, os, shutil, contextlib, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
from api import (HOME, HERE, book, source, status, save, load, require, setting,
                 checked_plan, queue_snapshot, busy)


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
    """Keep tool output bounded. The full details live on the individual pages."""
    def __init__(self):
        self.first = []
        self.count = 0

    def record(self, p):
        from text_layer import page_warnings
        p["warnings"] = page_warnings(p["blocks"])
        if p["warnings"]:
            self.count += 1
            if len(self.first) < 20:
                self.first.append(dict(source=p["source"], original=p["original"],
                                       messages=p["warnings"]))

    def fields(self):
        return dict(warning_count=self.count, warnings=self.first)


def prepare(d):
    import pymupdf as pdf
    from models import detect

    req = load(d / "request.json")
    dpi = req["dpi"]
    cache = d / "work"
    cache.mkdir(exist_ok=True)
    reused = 0
    warnings = Warnings()
    (d / "previews").mkdir(exist_ok=True)
    files, seen, signatures, pages, duplicates, near = {}, {}, [], [], [], []
    for ix, f in enumerate(req["files"], 1):
        path = source(f)
        key = file_hash(path)
        if "digests" in req:
            require(key == req["digests"][ix - 1], "输入文件已改变，请还原或创建新任务")
        if key in files:
            duplicates.append(dict(file=f, duplicate_of=files[key]))
            continue
        files[key] = f
        with pdf.open(path) as doc:
            require(doc.is_pdf and not doc.needs_pass, "仅处理未加密或已解锁的 PDF")
            started = time.time()
            for n, pg in enumerate(doc, 1):
                checkpoint(
                    d,
                    "layout",
                    file=f,
                    reused_layout=reused,
                    file_number=ix,
                    file_count=len(req["files"]),
                    page=n,
                    total=len(doc),
                    phase_start=started,
                    **warnings.fields(),
                )
                cached = cache / f"layout-{ix}-{n}.json"
                rec = load(cached) if cached.exists() else {}
                hit = (
                    rec.get("file") == key
                    and rec.get("dpi") == dpi
                    and (not rec.get("preview") or (d / rec["preview"]).is_file())
                )
                if hit:
                    digest = rec["digest"]
                    reused += 1
                else:
                    im = render(pg, dpi)
                    digest = fingerprint(im)
                if digest in seen:
                    if not hit:
                        save(cached, dict(file=key, dpi=dpi, digest=digest))
                    duplicates.append(
                        dict(file=f, original=n, duplicate_of=seen[digest])
                    )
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
                else:
                    if hit:
                        im = render(pg, dpi)
                    blocks = detect(im, first_page=n == 1)
                    size = im.size
                    im.thumbnail((1350, 1850))
                    atomic_image(im, d / preview, "JPEG", quality=87)
                    save(
                        cached,
                        dict(
                            file=key,
                            dpi=dpi,
                            digest=digest,
                            sig=sig,
                            blocks=blocks,
                            size=size,
                            preview=preview,
                        ),
                    )
                pages.append(
                    dict(
                        id=ident,
                        source=f,
                        original=n,
                        size=size,
                        sha256=digest,
                        preview=preview,
                        blocks=blocks,
                    )
                )
                warnings.record(pages[-1])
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
    if setting().get("auto_index") is True:
        # No externally visible review state between stages. Keep the same ticket
        # and compute lock, making the saved stage the crash recovery boundary.
        save(d / "plan.json", checked_plan(d))
        return True
    show_review(d, data, reused, warnings)
    return False


def show_review(d, data, reused=0, warnings=None):
    if warnings is None:
        warnings = Warnings()
        for p in data["pages"]:
            warnings.record(p)
    status(
        d,
        "review",
        pages=len(data["pages"]),
        removed=len(data["duplicates"]),
        near=len(data["near"]),
        reused_layout=reused,
        review=str(d / "review.html"),
        save_as=str(d / ("review-" + d.name + ".json")),
        next="请用户校对后导出 JSON，再调用 scan_index",
        **warnings.fields(),
    )


def extract(im, p, d, pg, dpi, lang, mode):
    from models import masked_text
    from text_layer import native_text

    blocks = p["blocks"]
    for b in blocks:
        if b["kind"] == "text":
            continue
        patch = im.crop(b["box"])
        key = fingerprint(patch)
        name = b["kind"] + "s/" + key + ".png"
        if not (d / name).exists():
            atomic_image(patch, d / name, "PNG")
        b["asset"] = name
    native = {}
    if mode == "auto":
        try:
            native = native_text(pg, blocks, dpi)
        except (RuntimeError, ValueError, OverflowError) as exc:
            print("文字层不可用，回退到遮罩 OCR", exc, file=sys.stderr)
    masked_text(im, blocks, lang=lang, native=native)


def passages(p, n):
    # All image references stay outside of the string passed to the encoder.
    text = "\n".join(b["text"] for b in p["blocks"] if b["kind"] == "text" and b.get("text")).strip()
    if not text:
        return
    info = dict(source=p["source"], original=p["original"], page=n)
    start = 0
    while start < len(text):
        end = min(len(text), start + 360)
        body = text[start:end].strip()
        if body:
            yield dict(**info, text=body)
        if end == len(text):
            break
        start = end - 52


def index(d):
    import numpy as np
    import pymupdf as pdf
    from models import vectors
    from publication import publish
    from retrieval import connect, ensure_book, make_ann
    from inputs import language

    data = load(d / "plan.json")
    if data.get("reviewed") is not True and setting().get("auto_index") is not True:
        show_review(d, load(d / "layout.json"))
        return
    request = load(d / "request.json")
    pages = data["pages"]
    cache = d / "work"
    for folder in ["formulas", "images", "work"]:
        (d / folder).mkdir(exist_ok=True)
    chunks = []
    counts = {"formula": 0, "image": 0}
    empty = []
    lang = language(request.get("ocr_lang", "auto"))
    mode = request.get("text_mode", "ocr")
    ocr = lang if lang != "zh_en" else "RapidOCR 3.10.1 PP-OCRv6 small"
    marker = hashlib.sha256((file_hash(d / "plan.json") + ocr + "/" + mode + "/2.1").encode()).hexdigest()
    warnings = Warnings()
    methods = dict(text_layer=0, ocr=0, empty=0)
    verified = set()
    reused = 0
    current = doc = None
    started = time.time()
    try:
        for n, p in enumerate(pages, 1):
            checkpoint(d, "ocr", page=n, total=len(pages), reused_ocr=reused,
                       phase_start=started, text_blocks=methods, **warnings.fields())
            f = p["source"]
            if f not in verified:
                require(
                    data["files"].get(file_hash(source(f))) == f,
                    "源 PDF 已改变，停止恢复。请还原源文件或创建新任务",
                )
                verified.add(f)
            info = cache / f"ocr-{n}.json"
            jpg = cache / f"page-{n}.jpg"
            rec = load(info) if info.exists() else {}
            if (
                rec.get("key") == marker
                and jpg.exists()
                and all(
                    (d / b["asset"]).is_file() for b in rec["blocks"] if "asset" in b
                )
            ):
                p["blocks"] = rec["blocks"]
                p["points"] = rec["points"]
                reused += 1
            else:
                if current != f:
                    if doc:
                        doc.close()
                    doc = pdf.open(source(f))
                    current = f
                pg = doc[p["original"] - 1]
                im = render(pg, data["dpi"])
                require(fingerprint(im) == p["sha256"], "源页像素不一致，请重新分析")
                extract(im, p, d, pg, data["dpi"], lang, mode)
                p["points"] = [pg.rect.width, pg.rect.height]
                atomic_image(im, jpg, "JPEG", quality=93, subsampling=0)
                save(info, dict(key=marker, blocks=p["blocks"], points=p["points"]))
            for b in p["blocks"]:
                if b["kind"] in counts:
                    counts[b["kind"]] += 1
                else:
                    methods[b["method"]] += 1
            warnings.record(p)
            rows = list(passages(p, n))
            chunks.extend(rows)
            if not rows:
                empty.append(n)
    finally:
        if doc:
            doc.close()
    data.update(
        model="multilingual-e5-small/int8",
        dimension=384,
        empty_text_pages=empty,
        ocr=ocr,
        ocr_lang=lang, text_mode=mode, text_blocks=methods,
    )
    matrix = np.empty((len(chunks), 384), np.float32)
    reused_vec = 0
    started = time.time()
    for i in range(0, len(chunks), 8):
        checkpoint(
            d,
            "embedding",
            done=i,
            total=len(chunks),
            reused_vectors=reused_vec,
            reused_ocr=reused,
            phase_start=started,
            **warnings.fields(),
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
    started = time.time()
    checkpoint(d, "publishing", page=0, pages=len(pages), **warnings.fields())
    tmp = cache / "ordered.pdf"
    with pdf.open() as out:
        for n, p in enumerate(pages, 1):
            if n % 25 == 0:
                checkpoint(d, "publishing", page=n, total=len(pages),
                           phase_start=started, **warnings.fields())
            w, h = p["points"]
            page = out.new_page(width=w, height=h)
            page.insert_image(page.rect, filename=str(cache / f"page-{n}.jpg"))
        out.save(tmp, deflate=True)
    os.replace(tmp, d / "ordered.pdf")
    save(d / "manifest.json", data)
    save(d / "chunks.json", chunks)
    np.save(cache / "vectors.npy", matrix, allow_pickle=False)
    os.replace(cache / "vectors.npy", d / "vectors.npy")
    method = make_ann(d, matrix)
    with contextlib.closing(connect()) as db:
        ensure_book(db, d)
    publish(d, data)
    status(
        d,
        "ready",
        pages=len(pages),
        removed=len(data["duplicates"]),
        near=len(data["near"]),
        reviewed=data["reviewed"],
        chunks=len(chunks),
        empty_text_count=len(empty),
        empty_first=empty[:25],
        pdf=str(d / "ordered.pdf"),
        reader=str(d / "read.html"),
        manifest=str(d / "manifest.json"),
        vector_backend=method,
        reused_layout=data.get("reused_layout", 0),
        reused_ocr=reused,
        reused_vectors=reused_vec,
        text_blocks=methods,
        **warnings.fields(),
        **counts,
    )
    shutil.rmtree(cache, ignore_errors=True)


def waiting_turn(d):
    # A killed queued process must not permanently block subsequent jobs.
    rows = queue_snapshot()
    position = next(s["queue_position"] for path, s in rows if path == d)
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
            pass
        except Exception as exc:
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
