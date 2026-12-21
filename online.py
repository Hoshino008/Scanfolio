"""On-demand Windows dependencies. Only the Python standard library is required."""
import base64
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
import hashlib
import http.client
from itertools import repeat
import json
import os
from pathlib import Path
import tempfile
import time
import urllib.parse
import urllib.request
import zlib

INDEX_SHA = "8475fb2cc9906384aeeca1e82d2dca6ec38d12d6497e655bcb0c5e42e0f01b6c"
ARCHIVE = "Scanfolio-2.1.0-Win64-Py314-Offline.zip"
ARCHIVE_SIZE = 344804347
GITHUB = "https://github.com/Hoshino008/Scanfolio/releases/download/v2.1.0/" + ARCHIVE
WHEEL_HOSTS = ("mirrors.tuna.tsinghua.edu.cn/pypi/web", "mirrors.aliyun.com/pypi",
               "files.pythonhosted.org")
MODEL_HOSTS = ("hf-mirror.com", "huggingface.co")
TRANSFER_ERRORS = (OSError, ValueError, zlib.error, http.client.HTTPException)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256")


def intact(path, item):
    return (path.is_file() and path.stat().st_size == item.size
            and digest(path).hexdigest() == item.sha)


def installed(site, item):
    """Compare the installed files with the pinned wheel RECORD, not just its version."""
    record = site / item.record
    if not record.is_file():
        return False
    skip = {record.parent.name + "/" + p for p in ("INSTALLER", "REQUESTED", "direct_url.json")}
    try:
        with record.open(encoding="utf-8", newline="") as f:
            rows = sorted((p, h) for p, h, _ in csv.reader(f)
                          if h and not p.startswith("../") and p not in skip)
        listing = "".join(f"{p}\t{h}\n" for p, h in rows)
        if hashlib.sha256(listing.encode()).hexdigest() != item.tree:
            return False
        for name, expected in rows:
            path = site / name
            if not path.resolve().is_relative_to(site):
                return False
            encoded = base64.urlsafe_b64encode(digest(path).digest()).decode().rstrip("=")
            if "sha256=" + encoded != expected:
                return False
        return True
    except (ValueError, OSError, csv.Error):
        return False


@dataclass(frozen=True)
class Item:
    name: str
    sha: str
    start: int
    packed: int
    size: int
    model: str = ""
    record: str = ""
    tree: str = ""
    blake2: str = ""

    @property
    def folder(self):
        return "weights" if self.model else "wheels"

    def mirrors(self):
        if self.model:
            return ["https://" + host + "/" + self.model for host in MODEL_HOSTS]
        h = self.blake2
        suffix = f"/packages/{h[:2]}/{h[2:4]}/{h[4:]}/{self.name}"
        return ["https://" + host + suffix for host in WHEEL_HOSTS]


def inventory(base, models, lock):
    data = (base / "online.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != INDEX_SHA:
        raise ValueError("在线安装清单不匹配，请重新解压在线安装包。")
    manifest = json.loads(data)
    pins = {}
    for line in lock.read_text(encoding="ascii").splitlines():
        package, sha = line.split(" --hash=sha256:")
        name, version = package.split("==")
        prefix = name.replace("-", "_") + "-" + version + "-"
        filename, = [n for n in manifest if n.startswith(prefix) and n.endswith(".whl")]
        pins[filename] = ("", sha)
    pins.update(models)
    if set(pins) != set(manifest):
        raise ValueError("依赖清单与版本不符")
    return [Item(name, pins[name][1], model=pins[name][0], **row)
            for name, row in manifest.items()]


def plan(base, home, items):
    site = (home / "venv/Lib/site-packages").resolve()
    cache = home / "cache/installer"
    sources, missing = {}, []
    for item in items:
        if item.model:
            if intact(home / "weights" / item.name, item):
                continue
        elif installed(site, item):
            continue
        for root in (base, cache):
            candidate = root / item.folder / item.name
            if intact(candidate, item):
                sources[item.name] = candidate
                break
        else:
            missing.append(item)
    return sources, missing


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("拒绝非 HTTPS 重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, span=None):
    headers = {"User-Agent": "Scanfolio-Installer/2.1", "Accept-Encoding": "identity"}
    if span:
        headers["Range"] = "bytes=" + span
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.build_opener(SecureRedirect()).open(req, timeout=25)


def store_file(stream, item, cache, *, archive):
    """Stream one entry into a unique sibling; publish only after SHA-256 matches."""
    target = cache / item.folder / item.name
    target.parent.mkdir(parents=True, exist_ok=True)
    remaining = item.packed if archive else item.size
    decoder = zlib.decompressobj(-15) if archive and item.model else None
    sha = hashlib.sha256()
    size = 0
    tick = time.monotonic()
    tmp = tempfile.NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False)
    try:
        with tmp:
            while remaining:
                block = stream.read(min(remaining, 256 * 1024))
                if not block:
                    raise ValueError("连接提前结束")
                remaining -= len(block)
                if decoder:
                    block = decoder.decompress(block, item.size - size + 1)
                    if decoder.unused_data or decoder.unconsumed_tail:
                        raise ValueError("异常压缩数据")
                size += len(block)
                if size > item.size:
                    raise ValueError("超出预期文件长度")
                tmp.write(block)
                sha.update(block)
                if time.monotonic() - tick > 4:
                    print(f"  {item.name}  {size / item.size:.0%}", flush=True)
                    tick = time.monotonic()
            if decoder and not decoder.eof:
                raise ValueError("压缩流不完整")
            if size != item.size or sha.hexdigest() != item.sha:
                raise ValueError("文件长度或 SHA-256 不匹配")
        os.replace(tmp.name, target)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    print(f"  已校验 {item.name}", flush=True)
    return target


def groups(items):
    """Batch adjacent missing entries, never request intervening payloads."""
    group = []
    for item in items:
        if group and item.start - (group[-1].start + group[-1].packed) > 256:
            yield group
            group = []
        group.append(item)
    if group:
        yield group


def from_github(group, cache, sources):
    first, last = group[0], group[-1]
    span = f"{first.start}-{last.start + last.packed - 1}"
    print(f"GitHub 正在下载 {len(group)} 项，从 {first.name} 开始。", flush=True)
    with request(GITHUB, span) as response:
        if (response.status != 206 or
                response.getheader("Content-Range") != f"bytes {span}/{ARCHIVE_SIZE}"):
            raise ValueError("服务器未返回指定的文件区间")
        pos = first.start
        for item in group:
            gap = item.start - pos
            if not 0 <= gap <= 256 or len(response.read(gap)) != gap:
                raise ValueError("无效的压缩包区间")
            sources[item.name] = store_file(response, item, cache, archive=True)
            pos = item.start + item.packed


def fallback(item, cache):
    for url in item.mirrors():
        host = urllib.parse.urlsplit(url).hostname
        print(f"尝试 {host}  {item.name}", flush=True)
        try:
            with request(url) as response:
                if response.status != 200:
                    raise ValueError(f"HTTP {response.status}")
                length = response.getheader("Content-Length")
                if length is not None and int(length) != item.size:
                    raise ValueError("文件长度不匹配")
                return store_file(response, item, cache, archive=False)
        except TRANSFER_ERRORS as exc:
            print(f"  {host} 下载失败，{exc}", flush=True)
    raise OSError(f"未能获取 {item.name}。已校验的文件已保留，请联网重试或使用离线包。")


def prepare(base, home, models, lock, check_only=False):
    items = inventory(base, models, lock)
    print("正在检查 Scanfolio 虚拟环境、模型和本地安装包…", flush=True)
    sources, missing = plan(base, home, items)
    cache = home / "cache/installer"
    for folder in (base, base.parent):
        archive = folder / ARCHIVE
        if not missing or not archive.is_file() or archive.stat().st_size != ARCHIVE_SIZE:
            continue
        if digest(archive).hexdigest() != "739ebc8d5c586ddefdf86aafc5badae953bda4a6c40e9e854b5adbbdce96d481":
            continue
        print("发现已校验的同版离线安装包。", flush=True)
        with archive.open("rb") as f:
            for item in missing:
                if not check_only:
                    f.seek(item.start)
                    sources[item.name] = store_file(f, item, cache, archive=True)
        missing = []
    mb = sum(item.packed for item in missing) / 1_000_000
    print(f"本地可用 {len(items)-len(missing)}/{len(items)} 项。"
          f"需下载 {len(missing)} 项，GitHub 传输量约 {mb:.2f} MB。", flush=True)
    if check_only:
        for item in missing:
            print("  需补齐", item.name)
        return
    for group in groups(missing):
        try:
            from_github(group, cache, sources)
        except TRANSFER_ERRORS as exc:
            print(f"GitHub 下载失败，转用镜像。原因为 {exc}", flush=True)
            pending = [item for item in group if item.name not in sources]
            with ThreadPoolExecutor(max_workers=4) as workers:
                results = workers.map(fallback, pending, repeat(cache), buffersize=4)
                for item, path in zip(pending, results):
                    sources[item.name] = path
    return sources
