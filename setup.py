"""Scanfolio installer for Windows x64, CPython 3.14. Networking is opt-in."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import venv
import sysconfig

BASE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("SCANFOLIO_HOME", Path.home() / ".scanfolio")).absolute()
WIN = os.name == "nt"
PY = HOME / "venv" / ("Scripts/python.exe" if WIN else "bin/python")
MODELS = {
    "layout.onnx": (
        "alex-dinh/PP-DocLayoutV3-ONNX/resolve/7952bce3e684c7aa90aa7bf47798e8efae3c0921/PP-DocLayoutV3.onnx",
        "d24809294b2f9f1a9a2767043a64df2714b66e5be056887be2233d1117d784f6",
    ),
    "embed.onnx": (
        "Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/onnx/model_quantized.onnx",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    ),
    "tokenizer.json": (
        "Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/tokenizer.json",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
}


def verify(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def weights(sources=None):
    for name, (_, sha) in MODELS.items():
        dest = HOME / "weights" / name
        if verify(dest, sha):
            print("校验通过", name)
            continue
        local = sources[name] if sources is not None else BASE / "weights" / name
        if not local.is_file():
            raise FileNotFoundError(f"缺少 weights/{name}，请完整解压新版安装包。")
        if local == HOME / "cache/installer/weights" / name and sources is not None:
            if not verify(local, sha):
                raise ValueError(name + " 校验失败。请重试。")
            os.replace(local, dest)
        else:
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                part = Path(f.name)
            try:
                shutil.copyfile(local, part)
                if not verify(part, sha):
                    raise ValueError(name + " 校验失败。请重新解压安装包。")
                os.replace(part, dest)
            finally:
                part.unlink(missing_ok=True)
        print("已复制并校验", name)


def locked_requirements():
    lock = BASE / "offline-lock.txt"
    if not verify(
        lock, "cf25e9fba9c44a5e30a2539200d3809c91345477d9d21e572f9d9f0178e7f41f"
    ):
        raise ValueError("依赖清单缺失或损坏。请完整解压安装包。")
    return lock


def install_deps(sources=None):
    lock = locked_requirements()
    wheels = BASE / "wheels"
    pending = []
    for line in lock.read_text(encoding="ascii").splitlines():
        package, sha = line.split(" --hash=sha256:")
        name, version = package.split("==")
        pattern = name.replace("-", "_") + "-" + version + "-*.whl"
        if sources is None:
            files = list(wheels.glob(pattern))
        else:
            files = [p for p in sources.values() if p.match(pattern)]
            if not files:
                continue
        if len(files) != 1 or not verify(files[0], sha):
            raise ValueError(f"依赖 {package} 缺失或损坏，请重新运行安装程序。")
        pending.append(f"{files[0].absolute().as_uri()} --hash=sha256:{sha}")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    pip = [str(PY), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    flags = ["install", "--no-index", "--no-cache-dir", "--require-hashes", "--only-binary=:all:"]
    if sources is None:
        subprocess.run(pip + flags + ["--find-links", str(wheels), "-r", str(lock)],
                       env=env, check=True)
    elif pending:
        # Only feed verified local files to pip. Repair broken same-version installs too.
        with tempfile.TemporaryDirectory(prefix="scanfolio-pip-") as tmp:
            subset = Path(tmp) / "required.txt"
            subset.write_text("\n".join(pending) + "\n", encoding="utf-8")
            subprocess.run(pip + flags + ["--no-deps", "--force-reinstall", "-r", str(subset)],
                           env=env, check=True)
    subprocess.run(pip + ["check"], env=env, check=True)


def cli(args):
    if args.dsh:
        p = Path(args.dsh.strip('"')).expanduser()
        if p.is_file():
            return str(p.absolute())
        raise ValueError("找不到指定的 DSH 启动器")
    if args.profile != "desktop":
        return shutil.which("dsh")
    suffix = Path("resources/runtime/cli/bin") / ("dsh.cmd" if WIN else "dsh")
    if WIN:
        roots = [
            Path(os.environ[k])
            for k in ("LOCALAPPDATA", "ProgramFiles")
            if k in os.environ
        ]
        candidates = [r / "Programs" for r in roots] + roots
        for base in candidates:
            for folder in base.glob("*[Dd]eep[Ss]eek*"):
                if (folder / suffix).is_file():
                    return str(folder / suffix)
        try:
            from tkinter import Tk, filedialog

            t = Tk()
            t.withdraw()
            picked = filedialog.askopenfilename(
                title="选择 DeepSeek Harness 的主程序或内置 dsh.cmd",
                filetypes=[("DeepSeek Harness", "*.exe *.cmd")],
            )
            t.destroy()
            if picked:
                p = Path(picked)
                if p.name.lower() == "dsh.cmd":
                    return str(p)
                if (p.parent / suffix).is_file():
                    return str(p.parent / suffix)
        except ImportError:
            pass
    else:
        for p in [
            Path(
                "/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"
            ),
            Path("/opt/DeepSeek Harness") / suffix,
        ]:
            if p.is_file():
                return str(p)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true", help="仅下载缺失或损坏的依赖和模型")
    ap.add_argument("--check", action="store_true", help="仅检查本地文件，不下载、不安装")
    ap.add_argument("--download-only", action="store_true", help="仅补齐并缓存缺失文件，不安装")
    ap.add_argument("--profile", default="desktop" if WIN else "web")
    ap.add_argument("--dsh", help="path to the dsh launcher")
    ap.add_argument(
        "--engine-only",
        action="store_true",
        help="install engine and bundle without changing the DSH profile",
    )
    ap.add_argument(
        "--sample", action="store_true", help="copy demo.pdf to the inbox if absent"
    )
    ap.add_argument(
        "--auto-index",
        action="store_true",
        help="continue automatically after layout without requiring manual review",
    )
    args = ap.parse_args()
    if sys.version_info[:2] != (3, 14) or sysconfig.get_platform() != "win-amd64":
        raise ValueError("安装需要 Windows x64 和 Python 3.14 标准版。")
    if sys.implementation.name != "cpython" or sysconfig.get_config_var(
        "Py_GIL_DISABLED"
    ):
        raise ValueError("请选择标准版 CPython，例如 py -3.14，避免使用 3.14t。")
    print("Scanfolio 2.1.0 /", sys.version.split()[0], sys.executable, flush=True)
    sources = None
    if args.online or args.check or args.download_only:
        sys.path.insert(0, str(BASE))
        from online import prepare
        if args.check or args.download_only:
            prepare(BASE, HOME, MODELS, locked_requirements(), check_only=args.check)
            return
    if not re.fullmatch("[a-zA-Z0-9_.-]+", args.profile) or args.profile.startswith(
        ("-", ".")
    ):
        raise ValueError("Profile 名无效")
    print(
        "请先完全退出 DeepSeek Harness 桌面版。如果弹出选择窗口，请选择主程序或内置 dsh.cmd。",
        flush=True,
    )
    executable = None if args.engine_only else cli(args)
    if not args.engine_only and not executable:
        raise ValueError(
            "未找到 DSH。请用 --dsh 指向内置 dsh.cmd 或 dsh，或指定 --engine-only 只安装引擎。"
        )
    if args.online:
        sources = prepare(BASE, HOME, MODELS, locked_requirements())
    for k in ["inbox", "books", "weights"]:
        (HOME / k).mkdir(parents=True, exist_ok=True)
    if not PY.is_file():
        venv.EnvBuilder(with_pip=True).create(HOME / "venv")
    target = subprocess.check_output(
        [
            str(PY),
            "-I",
            "-c",
            "import sys,sysconfig; print(sysconfig.get_platform(),sys.version_info.major,sys.version_info.minor, int(bool(sysconfig.get_config_var('Py_GIL_DISABLED'))))",
        ],
        text=True,
    ).strip()
    if target != "win-amd64 3 14 0":
        raise ValueError(
            f"已有虚拟环境是 {target}，需要 Windows x64 Python 3.14 标准版。请退出程序，备份并重命名 {HOME / 'venv'} 后重试，保留 books 和 inbox。"
        )
    print("[1/4] 安装并检查 Python 依赖。", flush=True)
    install_deps(sources)
    print("[2/4] 校验并复制本地模型文件。", flush=True)
    weights(sources)
    print("[3/4] 安装插件文件并自检。", flush=True)
    for folder in ["engine", "bundle"]:
        shutil.copytree(
            BASE / folder,
            HOME / folder,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"),
        )
    (HOME / "tests").mkdir(exist_ok=True)
    shutil.copyfile(BASE / "tests/check.py", HOME / "tests/check.py")
    settings = HOME / "settings.json"
    data = (
        json.loads(settings.read_text(encoding="utf-8-sig"))
        if settings.exists()
        else {"tesseract": ""}
    )
    data.setdefault("backup_dir", "")
    data.setdefault("provider", "cpu")
    data.setdefault("allowed_roots", [])
    data.setdefault("text_mode", "auto")
    data["auto_index"] = args.auto_index or data.get("auto_index") is True
    settings.write_text(json.dumps(data, indent=2), encoding="utf8")
    if args.sample and not (HOME / "inbox/demo.pdf").exists():
        shutil.copyfile(BASE / "examples/demo.pdf", HOME / "inbox/demo.pdf")
    subprocess.run(
        [str(PY), "-I", "-X", "utf8", str(BASE / "tests/check.py"), str(HOME)],
        check=True,
    )
    if executable:
        print("[4/4] 引擎自检通过，正在向 DeepSeek Harness 注册插件。", flush=True)
        subprocess.run(
            [
                executable,
                "plugin",
                "--profile",
                args.profile,
                "add",
                "file:" + (HOME / "bundle").as_posix(),
            ],
            check=True,
        )
        print("已注册到", args.profile, "。重启 Harness 后，在新会话调用 scan_list。")
    else:
        print("引擎已安装，待注册的插件目录", HOME / "bundle")
    print("PDF 收件箱", HOME / "inbox")
    print(
        "自动模式，需留意漏框风险。"
        if data["auto_index"]
        else "校对模式。请在 OCR 之前核对行内公式。"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("安装未完成", e, file=sys.stderr)
        sys.exit(1)
