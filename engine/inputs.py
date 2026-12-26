"""Resolve only local, administrator-configured input namespaces, formats and OCR languages."""
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from api import INBOX, require, setting

PDF_EXTS = frozenset({".pdf"})
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"})
TEXT_DOC_EXTS = frozenset({".md", ".markdown", ".txt", ".html", ".htm", ".jsonl"})
SUPPORTED_EXTS = PDF_EXTS | IMAGE_EXTS | TEXT_DOC_EXTS


def is_junction(path):
    if os.name != "nt":
        return False
    try:
        return getattr(path.lstat(), "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def reserved(part):
    if hasattr(os.path, "isreserved"):
        return os.path.isreserved(part)
    stem = part.partition(".")[0].rstrip(" ").upper()
    return bool(re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem))


def input_kind(path):
    suffix = Path(path).suffix.lower()
    if suffix in PDF_EXTS:
        return "pdf"
    if suffix in IMAGE_EXTS:
        return "image"
    if suffix in TEXT_DOC_EXTS:
        return "text_doc"
    return None


def roots():
    entries = setting().get("allowed_roots", [])
    require(type(entries) is list, "allowed_roots 需要绝对目录数组")
    result = {"": INBOX}
    for i, name in enumerate(entries, 1):
        require(isinstance(name, str) and Path(name).is_absolute(),
                "allowed_roots 需要绝对目录数组")
        result[f"@root{i}"] = Path(name)
    return result


def source(name, directories=None):
    # Absolute, drive-relative and UNC input never reach the filesystem.
    denied = "路径越权，仅允许收件箱或白名单目录中 scan_list 列出的相对路径"
    require(isinstance(name, str) and name and not re.search(r'[:\x00-\x1f<>"|?*]', name), denied)
    parts = name.replace("\\", "/").split("/")
    require(all(p and (p == "." or not p.endswith((" ", ".")) and
                       not (os.name == "nt" and reserved(p)))
                for p in parts), denied)
    key = parts.pop(0) if re.fullmatch(r"@root\d+", parts[0]) else ""
    directories = directories or roots()
    require(key in directories and parts, denied)
    root = directories[key].resolve()
    path = root.joinpath(*parts)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXTS:
        tip = "，可先在本机用 DjVuLibre 的 ddjvu 转为 PDF" if suffix in (".djvu", ".djv") else ""
        allowed = ", ".join(sorted(SUPPORTED_EXTS))
        raise ValueError(f"不支持的文件格式，支持 {allowed}，收到 {suffix or '无扩展名'}{tip}")
    target = path.resolve()
    require(target.is_relative_to(root) and target.suffix.lower() in SUPPORTED_EXTS, denied)
    require(target.is_file(), f"文件不存在或目录不可用：{name}")
    return target


def list_inputs():
    files, unavailable = [], []
    directories = roots()
    for key, base in directories.items():
        if not base.is_dir():
            unavailable.append(key or "inbox")
            continue
        prefix = key + "/" if key else ""
        for folder, dirs, names in os.walk(base, followlinks=False):
            parent = Path(folder)
            dirs[:] = [n for n in dirs if not is_junction(parent / n)
                       and not (parent / n).is_symlink()]
            for name in names:
                if Path(name).suffix.lower() in SUPPORTED_EXTS:
                    path = parent / name
                    relative = prefix + path.relative_to(base).as_posix()
                    try:
                        if source(relative, directories) == path.resolve():
                            files.append(relative)
                    except (ValueError, OSError):
                        continue
    return sorted(files), unavailable


def tesseract_info():
    exe = shutil.which("tesseract")
    info = dict(executable=exe, languages=[], hint="中英文可选 zh_en。俄文需安装 Tesseract、rus 和 eng，并将其加入 PATH。")
    if exe:
        try:
            result = subprocess.run([exe, "--list-langs"], timeout=10, check=True,
                                    capture_output=True, text=True, encoding="utf-8", errors="replace")
            info["languages"] = sorted(s.strip() for s in result.stdout.splitlines()
                                       if re.fullmatch(r"[\w/.-]+", s.strip()))
        except (OSError, subprocess.SubprocessError) as exc:
            info["error"] = str(exc)
    return info


def language(choice, check=True):
    # Freeze the concrete backend per job. "auto" inherits the 2.0 local default.
    if choice == "auto":
        choice = setting().get("tesseract") or "zh_en"
    require(isinstance(choice, str) and re.fullmatch(r"[A-Za-z0-9_]{1,24}(\+[A-Za-z0-9_]{1,24}){0,7}", choice),
            "ocr_lang 需要 auto、zh_en 或 Tesseract 语言组合，例如 rus+eng")
    if check and choice != "zh_en":
        info = tesseract_info()
        missing = sorted(set(choice.split("+")) - set(info["languages"]))
        require(not missing, f"Tesseract 不可用或缺少语言包 {', '.join(missing)}，请用 scan_doctor 检查")
    return choice
