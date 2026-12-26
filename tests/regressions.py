"""Synthetic regression scenarios for 2.2.1, with no access to installed books."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch
import zipfile

import pymupdf as pdf

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base / "engine"))
weights = Path(os.environ.get("SCANFOLIO_HOME", base)) / "weights"


def rejected(fn, message):
    try:
        fn()
    except ValueError as exc:
        assert message in str(exc), exc
    else:
        raise AssertionError(message)


def main(root):
    os.environ["SCANFOLIO_HOME"] = str(root)
    import api, models, retrieval, revisions, worker
    assert api.HOME == worker.HOME == retrieval.DB.parent == root
    api.WEIGHTS = models.WEIGHTS = weights
    inbox = api.INBOX
    inbox.mkdir()
    api.save(root / "settings.json", dict(auto_index=False))

    def call(tool, **kw):
        return api.run("scan_" + tool, kw)

    def search(q, **kw):
        return call("search", query=q, mode="keyword", **kw)["hits"]

    def prepare(name, **kw):
        return call("prepare", files=[name], sync=True, **kw)["job"]

    # Start from a 2.1-shaped catalog including an existing unrelated row.
    db = sqlite3.connect(retrieval.DB)
    db.executescript("""CREATE TABLE passage(id INTEGER PRIMARY KEY, job TEXT, idx INTEGER,
        page INTEGER, src TEXT, original INTEGER, body TEXT, UNIQUE(job,idx));
        INSERT INTO passage VALUES(1,'legacy',0,1,'old.pdf',1,'existing');""")
    db.close()
    f = inbox / "quiz.jsonl"
    f.write_text('{"id":"Q010","answer":"AppleTree"}\n{"id":"Q011","answer":"OrangeTree"}\n')
    j = prepare(f.name, tags=["questions"])
    for q, other in [("Q010", "Q011"), ("Q011", "Q010")]:
        hit, = search(q, jobs=[j], dedupe="chunk")
        assert hit["item_id"] == q and other not in hit["text"]
    db = sqlite3.connect(retrieval.DB)
    assert db.execute("select body,heading,item_id from passage where job='legacy'").fetchone() == ("existing", "", "")
    db.close()
    rejected(lambda: prepare(f.name, default_searchable=False), "scan_tag")
    rejected(lambda: prepare(f.name, tags=["solutions"]), "scan_tag")
    rejected(lambda: prepare(f.name, linked_jobs=[j]), "scan_tag")
    assert call("status", job=j)["tags"] == ["questions"]
    call("tag", job=j, tags=["solutions"], default_searchable=False)
    rejected(lambda: search("Q011"), "尚无")
    rejected(lambda: search("Q011", jobs=[j], exclude_tags=["solutions"]), "尚无")
    rejected(lambda: search("Q011", jobs=[j], tags=["questions"]), "尚无")
    assert search("Q011", tags=["solutions"])[0]["job"] == j
    print("PASS legacy migration, record boundaries, metadata conflicts and isolation")

    review = prepare(f.name, review_mode="review", fresh=True)
    rejected(lambda: call("index", job=review, sync=True), "校对")
    r = call("index", job=review, sync=True, review_mode="skip")
    assert r["state"] == "ready" and not r["reviewed"]
    path = inbox / "native.pdf"
    with pdf.open() as doc:
        for i in range(3):
            page = doc.new_page()
            page.insert_text((70, 80), "Exam question find the limit", fontsize=18)
            page.insert_text((70, 400), "ManualSolution omit this answer", fontsize=14)
            page.draw_rect(pdf.Rect(50, 140, 180, 180), fill=(0.1, 0.2, 0.5))
            page.insert_text((70, 164), "Q002", fontsize=16, color=(1, 1, 1))
            page.insert_text((70, 240), "InvisibleWhite", color=(1, 1, 1))
            if i == 2:
                page.draw_circle((300, 200), 40, fill=(1, 0, 0))
        doc.save(path)
    j = prepare(path.name, text_mode="native", review_mode="review")
    d = api.book(j)
    layout = api.load(d / "layout.json")
    assert len(layout["pages"]) == 2 and len(layout["duplicates"]) == 1
    for page in layout["pages"]:
        page["confirmed"] = True
        page["blocks"] = [b for b in page["blocks"] if "ManualSolution" not in b.get("text", "")]
    api.save(d / f"review-{j}.json", layout)
    call("index", job=j, sync=True)
    assert not search("ManualSolution", jobs=[j])
    r = call("reindex", job=j, pages=[1])
    assert r["job"] == j and r["reviewed"] and not search("ManualSolution", jobs=[j])
    assert search("Q002", jobs=[j]) and not search("InvisibleWhite", jobs=[j])
    print("PASS explicit skip, native dedup, image difference, badges and manual exclusions")

    def snapshot():
        return {name: hashlib.sha256((d / name).read_bytes()).digest()
                for name in revisions.FILES if (d / name).exists()}
    before = snapshot()
    original = revisions.file_operation

    def fail_once(fn, src, dst):
        if Path(src).name == "manifest.json":
            raise OSError("interrupted")
        return original(fn, src, dst)

    with patch.object(revisions, "file_operation", fail_once):
        try:
            call("reindex", job=j, pages=[1])
        except OSError as exc:
            assert "interrupted" in str(exc)
        else:
            raise AssertionError("No fault injected")
    assert before == snapshot() and not revisions.JOURNAL.exists()
    assert search("Q002", jobs=[j])
    path.write_bytes(path.read_bytes() + b"\n%changed")
    rejected(lambda: call("reindex", job=j, pages=[1]), "fresh=true")
    assert before == snapshot()
    print("PASS interrupted commit rollback and changed source rejection")

    for include in (True, False):
        out = call("export", job=j, include_pdf=include)
        with zipfile.ZipFile(out["archive"]) as z:
            prefix = "books/" + j + "/"
            assert (prefix + "ordered.pdf" in z.namelist()) == include
            assert ('"has_pdf":' + json.dumps(include)) in z.read(prefix + "read.html").decode()
            st = json.loads(z.read(prefix + "status.json"))
            assert st["pdf"] == ("ordered.pdf" if include else None)
            for name, digest in json.loads(z.read("SHA256.json")).items():
                payload = z.read(name)
                assert hashlib.sha256(payload).hexdigest() == digest
                assert root.name.encode() not in payload, name
    report = worker.compute_book_coverage([
        dict(source="a.pdf", original=1, coverage=dict(native_chars=100, indexed_chars=0)),
        dict(source="b.png", original=1, coverage=dict(native_chars=0, indexed_chars=100))])
    assert report["coverage_ratio"] == 0 and report["gap_count"] == 1
    assert report["ocr_only_chars"] == 100
    assert worker.compute_book_coverage([dict(blocks=[])])["coverage_ratio"] is None
    print("PASS portable archives, optional PDF, hash checks and mixed coverage")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="sf-regress-") as tmp:
        main(Path(tmp))
