"""Generate a portable reader, NAS backups, and self-contained vector archives."""

from api import HOME, HERE, load, require, setting
from pathlib import Path
import hashlib, json, os, re, secrets, sqlite3, tempfile, zipfile


def reader_html(d, data, has_pdf):
    meta = {
        "job": d.name,
        "pages": data["pages"],
        "reviewed": data["reviewed"],
        "has_pdf": has_pdf,
    }
    for p in meta["pages"]:
        require(re.fullmatch(r"previews/p[0-9]+\.jpg", p["preview"]), "页面资源名异常")
        for b in p["blocks"]:
            if b.get("asset"):
                require(
                    re.fullmatch(r"(formulas|images)/[0-9a-f]{64}\.png", b["asset"]),
                    "图像资源名异常",
                )
    safe = (
        json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    return (HERE / "read.html").read_text(encoding="utf8").replace("__SCANFOLIO__", safe)


def publish(d, data, *, output=None):
    root = output or d
    temp = root / ("read-" + secrets.token_hex(5) + ".tmp")
    temp.write_text(reader_html(d, data, (d / "ordered.pdf").is_file()), encoding="utf8")
    os.replace(temp, root / "read.html")


def _portable_files(d, manifest, st, has_pdf):
    # Only carry portable status fields. Never copy host paths, logs or errors.
    fields = ("job", "state", "updated", "pages", "removed", "near", "reviewed",
              "chunks", "empty_text_count", "empty_first", "text_blocks", "coverage",
              "tags", "default_searchable", "linked_jobs", "warning_count",
              "warning_summary", "warnings", "formula", "image")
    status = {key: st[key] for key in fields if key in st}
    status.update(pdf="ordered.pdf" if has_pdf else None, reader="read.html",
                  manifest="manifest.json", vector_backend="exact")
    return {"status.json": json.dumps(status, ensure_ascii=False).encode("utf8"),
            "read.html": reader_html(d, manifest, has_pdf).encode("utf8")}


def _collect_book_files(d, include_pdf=True):
    from inputs import is_junction

    names = [
        "read.html",
        "manifest.json",
        "chunks.json",
        "vectors.npy",
        "request.json",
        "layout.json",
    ]
    if include_pdf and (d / "ordered.pdf").is_file():
        names.append("ordered.pdf")
    for opt in ("plan.json", "status.json", "validation.json"):
        if (d / opt).is_file():
            names.append(opt)
    for folder in ["images", "formulas", "previews"]:
        base = d / folder
        if not base.exists():
            continue
        require(not base.is_symlink() and not is_junction(base), "不允许备份外部链接")
        names.extend(
            p.relative_to(d).as_posix()
            for p in sorted(base.iterdir())
            if p.suffix in (".png", ".jpg")
        )
    return names


def backup(d):
    configured = setting().get("backup_dir")
    require(
        configured and Path(configured).is_absolute(),
        "请先手动在设置中填写 backup_dir 绝对路径",
    )
    root = Path(configured)
    require(root.is_dir(), "备份目录不可用，请检查 NAS 挂载或网络")
    dest = root / f"Scanfolio-{d.name}.zip"
    require(not dest.exists(), "该任务已有同名备份，未覆盖")
    if not (d / "read.html").exists():
        publish(d, load(d / "manifest.json"))
    names = _collect_book_files(d, include_pdf=True)
    portable = _portable_files(d, load(d / "manifest.json"), load(d / "status.json"),
                               "ordered.pdf" in names)
    tmp = root / f".scanfolio-{secrets.token_hex(12)}.part"
    try:
        hashes = {}
        with zipfile.ZipFile(tmp, "x", allowZip64=True) as z:
            for name in names:
                path = d / name
                require(
                    not path.is_symlink()
                    and path.resolve().is_relative_to(d.resolve()),
                    "资源文件越界",
                )
                if name in portable:
                    hashes[name] = hashlib.sha256(portable[name]).hexdigest()
                    z.writestr(name, portable[name])
                    continue
                h = hashlib.sha256()
                with path.open("rb") as inp, z.open(name, "w", force_zip64=True) as out:
                    while block := inp.read(1024 * 1024):
                        h.update(block)
                        out.write(block)
                hashes[name] = h.hexdigest()
            z.writestr("SHA256.json", json.dumps(hashes, indent=2))
        with zipfile.ZipFile(tmp) as z:
            require(json.loads(z.read("SHA256.json")) == hashes, "备份清单校验失败")
            for name, digest in hashes.items():
                with z.open(name) as stream:
                    require(hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                            f"备份校验失败 {name}")
        from filelock import FileLock

        with FileLock(str(d / "backup.lock"), timeout=5):
            require(not dest.exists(), "备份已存在")
            os.rename(tmp, dest)
        return dict(
            job=d.name,
            archive=str(dest),
            files=len(names),
            bytes=dest.stat().st_size,
            verified=True,
        )
    finally:
        tmp.unlink(missing_ok=True)


def export_archive(d, *, include_pdf=True):
    """Export a self-contained portable Scanfolio vector archive with isolated SQLite catalog."""
    from retrieval import ensure_book

    configured = setting().get("backup_dir")
    if configured and Path(configured).is_absolute() and Path(configured).is_dir():
        root = Path(configured)
    else:
        root = HOME / "exports"
        root.mkdir(parents=True, exist_ok=True)

    if not (d / "read.html").exists():
        publish(d, load(d / "manifest.json"))
    st = load(d / "status.json")
    manifest = load(d / "manifest.json")
    req = load(d / "request.json")
    title = Path(req["files"][0]).stem
    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", title)[:48] or d.name
    dest = root / f"{safe_title}-{d.name}-Scanfolio.zip"
    if dest.exists():
        dest = root / f"{safe_title}-{d.name}-{secrets.token_hex(3)}.zip"

    names = _collect_book_files(d, include_pdf=include_pdf)
    portable = _portable_files(d, manifest, st, "ordered.pdf" in names)
    names = [name for name in names if name != "validation.json"]
    tmp_zip = root / f".export-{secrets.token_hex(12)}.part"
    with tempfile.TemporaryDirectory(prefix="sf-exp-") as td:
        iso_db = Path(td) / "catalog-v2.sqlite3"
        con = sqlite3.connect(str(iso_db))
        con.execute("PRAGMA journal_mode=DELETE")
        con.executescript("""
          CREATE TABLE IF NOT EXISTS catalog(job TEXT PRIMARY KEY, stamp TEXT, n INTEGER);
          CREATE TABLE IF NOT EXISTS passage(id INTEGER PRIMARY KEY, job TEXT, idx INTEGER, page INTEGER,
               src TEXT, original INTEGER, body TEXT, heading TEXT DEFAULT '', item_id TEXT DEFAULT '', UNIQUE(job,idx));
          CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(tokens, tokenize='unicode61');
          CREATE TABLE IF NOT EXISTS locator(job TEXT, page INTEGER, src TEXT, original INTEGER,
               label TEXT, normalized TEXT);
          CREATE INDEX IF NOT EXISTS lookup ON locator(job, normalized);
        """)
        ensure_book(con, d)
        con.commit()
        con.close()

        validation = dict(
            job=d.name,
            title=title,
            state=st["state"],
            pages=st.get("pages"),
            chunks=st.get("chunks"),
            coverage=manifest.get("coverage"),
            tags=manifest.get("tags", []),
            default_searchable=manifest.get("default_searchable", True),
            linked_jobs=manifest.get("linked_jobs", []),
            include_pdf=include_pdf and (d / "ordered.pdf").is_file(),
        )
        readme = (
            f"# {title}｜Scanfolio 向量档案\n\n"
            f"- 任务 ID：`{d.name}`（状态：`{st['state']}`）\n"
            f"- 页数：{st.get('pages')} 页，正文片段：{st.get('chunks')} 段（384 维 `multilingual-e5-small/int8`）\n"
            f"- 导入方法：将 `books/{d.name}/` 复制到 `%USERPROFILE%\\.scanfolio\\books\\` 即可使用 `scan_search` / `scan_reader`。\n"
        )
        try:
            hashes = {}
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
                def add_bytes(arc, b):
                    hashes[arc] = hashlib.sha256(b).hexdigest()
                    z.writestr(arc, b)

                def add_file(arc, fp):
                    h = hashlib.sha256()
                    with fp.open("rb") as inp, z.open(arc, "w", force_zip64=True) as out:
                        while blk := inp.read(1024 * 1024):
                            h.update(blk)
                            out.write(blk)
                    hashes[arc] = h.hexdigest()

                add_bytes("README.md", readme.encode("utf-8"))
                add_bytes("validation.json", json.dumps(validation, ensure_ascii=False, indent=2).encode("utf-8"))
                add_file("catalog-v2.sqlite3", iso_db)
                for name in names:
                    path = d / name
                    require(not path.is_symlink() and path.resolve().is_relative_to(d.resolve()), "资源文件越界")
                    arc = f"books/{d.name}/{name}"
                    if name in portable:
                        add_bytes(arc, portable[name])
                    else:
                        add_file(arc, path)
                z.writestr("SHA256.json", json.dumps(hashes, ensure_ascii=False, indent=2))

            with zipfile.ZipFile(tmp_zip) as z:
                require(json.loads(z.read("SHA256.json")) == hashes, "归档校验失败")
                for name, digest in hashes.items():
                    with z.open(name) as stream:
                        require(hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                                f"归档文件校验失败 {name}")
            os.replace(tmp_zip, dest)
            return dict(
                job=d.name,
                archive=str(dest),
                files=len(hashes),
                bytes=dest.stat().st_size,
                verified=True,
                include_pdf=include_pdf and (d / "ordered.pdf").is_file(),
            )
        finally:
            tmp_zip.unlink(missing_ok=True)
