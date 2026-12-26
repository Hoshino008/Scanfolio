"""Exercise the real worker in a temporary, isolated library. Does not touch installed books."""

import os, sys, shutil, json, time, zipfile, hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "engine"))
sys.path.insert(0, str(root / "tests"))
from isolated import library
installed = Path(
    os.environ.get("SCANFOLIO_HOME", Path.home() / ".scanfolio")
).absolute()
with library("sf-test-") as tmp:
    h = Path(tmp)
    shutil.copytree(installed / "weights", h / "weights")
    from api import run, save, book
    import numpy as np
    from retrieval import make_ann, dense
    import pymupdf

    box = h / "inbox"
    box.mkdir()
    (h / "archive").mkdir()
    save(h / "settings.json", dict(auto_index=True, backup_dir=str(h / "archive")))
    f = box / "sample.pdf"
    with pymupdf.open(root / "examples/demo.pdf") as doc:
        doc.select([1, 0, 1, 0])
        doc.save(f)

    def call(tool, **kwargs):
        return run("scan_" + tool, kwargs)

    def wait(job, states, stopped=False):
        for _ in range(6000):
            st = call("status", job=job)
            if st["state"] in states and (not stopped or not st["worker_active"]):
                return st
            if st["state"] == "error":
                raise RuntimeError(st)
            time.sleep(0.05)
        raise TimeoutError(st)

    def denied(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError("expected rejected operation")

    j = call("prepare", files=[f.name], dpi=180)["job"]
    d = book(j)
    st = wait(j, ["layout"])
    call("pause", job=j)
    wait(j, ["paused"], True)
    assert (d / "work/layout-1-1.json").exists()
    call("resume", job=j)
    # auto_index chains directly through the layout/index boundary.
    wait(j, ["ocr"])
    assert (d / "plan.json").is_file() and not (d / f"review-{j}.json").exists()
    print("PASS layout checkpoint", flush=True)
    call("pause", job=j)
    wait(j, ["paused"], True)
    assert (d / "work/ocr-1.json").is_file()
    original = f.read_bytes()
    f.write_bytes(original + b"\n%changed")
    call("resume", job=j)
    assert "源文档已改变" in wait(j, ["error"], True)["message"]
    f.write_bytes(original)
    call("resume", job=j)
    st = wait(j, ["ready"], True)
    assert st["reused_layout"] >= 1
    assert st["reused_ocr"] >= 1 and not st["reviewed"] and not (d / "work").exists()
    print("PASS changed-source guard, OCR checkpoint", flush=True)
    shutil.copyfile(f, box / "renamed.pdf")
    results = call("batch", files=[f.name, "renamed.pdf"], dpi=180)["items"]
    assert all(x["job"] == j and x["reused"] for x in results)
    assert call("reader", job=j, page=2)["url"].endswith("#p=2")
    assert (
        call("search", jobs=[j], query="焦耳热", mode="keyword")["hits"][0]["page"] == 1
    )
    assert (
        call("search", jobs=[j], query="采样频率", mode="hybrid")["hits"][0]["page"]
        == 2
    )
    assert not call("search", jobs=[j], query="NEVERFOUND_INIT999", mode="keyword")[
        "hits"
    ]
    backup = call("backup", job=j)
    with zipfile.ZipFile(backup["archive"]) as z:
        for name, checksum in json.loads(z.read("SHA256.json")).items():
            assert hashlib.sha256(z.read(name)).hexdigest() == checksum
    denied(lambda: call("backup", job=j))
    print(
        "PASS cross-job dedup, search, reader link, snapshot and no overwrite",
        flush=True,
    )
    a = h / "synthetic"
    a.mkdir()
    vec = np.random.default_rng(23).normal(size=(800, 384)).astype("f")
    vec /= np.linalg.norm(vec, axis=1, keepdims=True)
    np.save(a / "vectors.npy", vec)
    assert make_ann(a, vec) == "hnsw"
    for exact in (True, False):
        hits, method = dense(a, vec[123], len(vec), 50, exact)
        assert max(hits)[2] == 123 and method == ("exact" if exact else "hnsw")
    print("PASS HNSW and exact match")
