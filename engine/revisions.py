"""Commit a reindex under a reader lock. Recover interrupted replacements on next use."""
import os
import shutil
from filelock import FileLock
from api import HOME, book, save, load, require, file_operation

JOURNAL = HOME / ".reindex.json"
FILES = ("chunks.json", "vectors.npy", "passages.usearch", "manifest.json", "read.html", "status.json")


def library_lock():
    return FileLock(str(HOME / "catalog.lock"), timeout=120)


def recover():
    if not JOURNAL.exists():
        return
    log = load(JOURNAL)
    d = book(log["job"])
    for name in FILES:
        old = d / (name + ".prior")
        if old.exists():
            require(not old.is_symlink(), "恢复文件异常")
            file_operation(os.replace, old, d / name)
        elif name in log["absent"]:
            (d / name).unlink(missing_ok=True)
    JOURNAL.unlink()


def commit(d, stage):
    """The old snapshots survive process termination until all replacements succeed."""
    absent = []
    for name in FILES:
        src = d / name
        backup = d / (name + ".prior")
        backup.unlink(missing_ok=True)
        if not src.exists():
            absent.append(name)
        else:
            require(not src.is_symlink() and src.is_file(), "索引文件异常")
            try:
                os.link(src, backup)
            except OSError:
                shutil.copy2(src, backup)
    save(JOURNAL, dict(job=d.name, absent=absent))
    try:
        for name in FILES:
            if name == "passages.usearch" and not (stage / name).exists():
                (d / name).unlink(missing_ok=True)
            else:
                file_operation(os.replace, stage / name, d / name)
        # The SQLite cache is rebuilt lazily from chunks.json by ensure_book.
        JOURNAL.unlink()
    except BaseException:
        recover()
        raise
    for name in FILES:
        try:
            (d / (name + ".prior")).unlink(missing_ok=True)
        except OSError:
            pass
