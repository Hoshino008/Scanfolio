"""Interactive local shortcuts for Windows. Paths come only from the local user."""

from pathlib import Path
import json, os, subprocess, sys

sys.path.insert(0, str(Path(__file__).absolute().parent))
from api import (
    READY_STATES,
    INBOX,
    HOME,
    book,
    load,
    save,
    checked_plan,
    setting,
    require,
    all_books,
    run,
)
from filelock import FileLock


def import_review(path):
    require(
        path.is_file() and path.stat().st_size < 128_000_000, "校对文件不存在或体积异常"
    )
    doc = load(path)
    d = book(doc["job"])
    with FileLock(str(d / "submit.lock"), timeout=5):
        require(load(d / "status.json")["state"] == "review", "本任务未处于校对阶段")
        require(not path.name.startswith("draft-"), "草稿不能用于确认，请导出校对结果")
        checked_plan(d, path)
        dst = d / ("review-" + d.name + ".json")
        if dst.is_file():
            require(load(dst) == doc, "该书已有不同校对结果，未覆盖，请手动核对")
        else:
            save(dst, doc)
    return d.name


def diagnose():
    profile = Path.home() / ".dsh/profiles/desktop/package.json"
    try:
        data = load(profile)
        dependency = data.get("dependencies", {}).get("dsh-scanfolio")
        registered = "dsh-scanfolio" in data.get("dsh", {}).get("profile", {}).get("bundles", [])
        print("desktop 依赖", dependency or "缺失", "插件列表", "已登记" if registered else "缺失")
        if dependency and dependency.startswith("file:"):
            if (profile.parent / dependency[5:]).resolve() != (HOME / "bundle").resolve():
                print("注意，注册目录与当前 SCANFOLIO_HOME 不一致。")
    except (OSError, ValueError) as exc:
        print("无法读取 desktop 注册信息", exc)
    print("以上仅核对配置，实际加载请在 Harness 新会话调用 scan_doctor。")
    print(json.dumps(run("scan_doctor", {}), ensure_ascii=False, indent=2), flush=True)
    subprocess.run([sys.executable, "-I", "-X", "utf8", str(HOME / "tests/check.py"),
                    str(HOME)], check=True)


def pick(folder):
    import tkinter as tk
    from tkinter import filedialog

    app = tk.Tk()
    app.withdraw()
    try:
        if folder:
            return filedialog.askdirectory(
                title=folder, mustexist=True
            )
        return filedialog.askopenfilename(
            title="选择刚导出的 review-任务编号.json",
            filetypes=[("校对结果", "*.json")],
            initialdir=str(Path.home() / "Downloads"),
        )
    finally:
        app.destroy()


def main():
    if sys.argv[1:] == ["--doctor"]:
        diagnose()
        return
    while True:
        try:
            print(
                "\nScanfolio 2.2.1    1 收件箱   2 阅读与校对   3 导入校对结果   4 设置备份目录"
                "\n                 5 诊断与自检   6 添加只读书库目录   0 退出"
            )
            cmd = input("输入编号 > ").strip()
            if cmd == "0":
                break
            if cmd == "1":
                os.startfile(str(INBOX))
            elif cmd == "2":
                entries = []
                for d in all_books():
                    st = load(d / "status.json")
                    if st["state"] in ("review", *READY_STATES):
                        entries.append(d)
                        print(
                            len(entries),
                            {"review": "校对", "ready_with_gaps": "阅读（有缺页风险）"}.get(st["state"], "阅读"),
                            load(d / "request.json")["files"][0],
                            d.name,
                        )
                if not entries:
                    print("暂无可以阅读或校对的任务。")
                    continue
                n = int(input("书目序号，0 返回 > "))
                if not 1 <= n <= len(entries):
                    continue
                d = entries[n - 1]
                target = (
                    d / "review.html"
                    if load(d / "status.json")["state"] == "review"
                    else Path(run("scan_reader", {"job": d.name})["reader"])
                )
                os.startfile(str(target))
            elif cmd == "3":
                f = pick(False)
                if f:
                    print(
                        "校对结果已导入。请让模型调用 scan_index，任务编号",
                        import_review(Path(f)),
                    )
            elif cmd == "4":
                dest = pick("选择本地备份目录或已挂载的 NAS 目录")
                if dest:
                    cfg = setting()
                    cfg["backup_dir"] = str(Path(dest).absolute())
                    save(HOME / "settings.json", cfg)
                    print("已保存目录。备份和便携导出会写入此目录。")
            elif cmd == "5":
                diagnose()
            elif cmd == "6":
                dest = pick("选择允许插件读取 PDF、图片和文本文档的目录")
                if dest:
                    cfg = setting()
                    roots = cfg.setdefault("allowed_roots", [])
                    path = str(Path(dest).resolve())
                    if path not in roots:
                        roots.append(path)
                        save(HOME / "settings.json", cfg)
                    print(f"只读目录 @root{roots.index(path) + 1}/，可用 scan_list 查看。")
        except (EOFError, KeyboardInterrupt):
            break
        except Exception as e:
            print("操作未完成", e)


if __name__ == "__main__":
    main()
