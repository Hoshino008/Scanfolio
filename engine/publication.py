"""Generate a portable reader and optional, user-configured NAS snapshots."""

from api import is_junction, HERE, load, require, setting
from pathlib import Path
import hashlib, json, os, re, secrets, zipfile


def publish(d, data):
    meta = {"job": d.name, "pages": data["pages"], "reviewed": data["reviewed"]}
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
    temp = d / ("read-" + secrets.token_hex(5) + ".tmp")
    temp.write_text(
        (HERE / "read.html").read_text(encoding="utf8").replace("__SCANFOLIO__", safe),
        encoding="utf8",
    )
    os.replace(temp, d / "read.html")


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
    names = [
        "read.html",
        "manifest.json",
        "ordered.pdf",
        "chunks.json",
        "vectors.npy",
        "request.json",
        "layout.json",
    ]
    for folder in ["images", "formulas", "previews"]:
        base = d / folder
        require(not base.is_symlink() and not is_junction(base), "不允许备份外部链接")
        names.extend(
            p.relative_to(d).as_posix()
            for p in sorted(base.iterdir())
            if p.suffix in (".png", ".jpg")
        )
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
