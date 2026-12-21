"""Noninteractive regression using only the supplied example and a unique new task."""

import os, sys, time
from pathlib import Path

home = Path(os.environ.get("SCANFOLIO_HOME", Path.home() / ".scanfolio")).absolute()
sys.path.insert(0, str(home / "engine"))
import numpy as np
import pymupdf
from PIL import Image
from api import run, load, save, book, checked_plan, setting
from worker import render


def wait(job, state):
    for i in range(480):
        result = run("scan_status", dict(job=job))
        if result["state"] == "error":
            raise RuntimeError(result)
        if result["state"] == state:
            return result
        time.sleep(1)
    raise TimeoutError(job)


# The test uses only the bundled fixture, never an existing file from the inbox.
if setting().get("auto_index") is True:
    raise SystemExit("demo.py 需要人工校对模式，请改用 tests/windows.py 运行隔离回归。")
name = "fixture_" + os.urandom(5).hex() + ".pdf"
source = home / "inbox" / name
with source.open("xb") as f:
    f.write(
        (Path(__file__).resolve().parents[1] / "examples" / "demo.pdf").read_bytes()
    )
try:
    job = run("scan_prepare", dict(files=[name, name], dpi=180, fresh=True))["job"]
    print("job", job, flush=True)
    result = wait(job, "review")
    d = book(job)
    assert result["pages"] == 2 and result["removed"] == 2
    layout = load(d / "layout.json")
    try:
        checked_plan(d)
    except ValueError:
        pass
    else:
        raise AssertionError("expected review gate")
    layout["pages"].reverse()
    layout["pages"][0]["labels"] = ["Theorem 2.3", "(3.12)"]
    for p in layout["pages"]:
        p["confirmed"] = True
    save(d / ("review-" + job + ".json"), layout)
    run("scan_index", dict(job=job))
    r = wait(job, "ready")
    assert r["formula"] == 1 and r["image"] == 1 and r["reviewed"]
    p = run("scan_page", dict(job=job, page=1))
    assert p["original"] == 2 and "焦耳热" in "".join(
        b.get("text", "") for b in p["blocks"]
    )
    with pymupdf.open(source) as doc:
        im = render(doc[1], 180)
        for b in run("scan_assets", dict(job=job))["assets"]:
            assert Image.open(b["path"]).tobytes() == im.crop(b["box"]).tobytes()
    with pymupdf.open(d / "ordered.pdf") as new:
        assert len(new) == 2 and not any(pg.get_text() for pg in new)
    chunks = load(d / "chunks.json")
    for label in layout["pages"][0]["labels"]:
        assert label not in str(chunks)
        ref = run("scan_search", dict(query=label, mode="keyword", jobs=[job]))["hits"][0]
        assert ref["chunk"] is None and ref["page"] == 1 and ref["original"] == 2
    assert np.load(d / "vectors.npy", allow_pickle=False).shape == (len(chunks), 384)
    assert "Q =" not in str(chunks) and ".png" not in str(chunks)
    hit = run("scan_search", dict(query="采样频率太低会怎样", jobs=[job], k=1))["hits"][
        0
    ]
    assert hit["page"] == 2 and hit["original"] == 1
    print("PASS", r["pages"], "pages", len(chunks), "chunks; top hit", hit["score"])
finally:
    source.unlink()
