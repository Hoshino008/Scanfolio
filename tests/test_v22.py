"""Comprehensive test suite for Scanfolio 2.2.1 multimodal, native PDF, coverage, isolation & reindex."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
WEIGHTS = Path(os.environ.get("SCANFOLIO_HOME", BASE)).absolute() / "weights"


def make_test_images(inbox):
    from PIL import Image, ImageDraw
    import sys
    sys.path.insert(0, str(BASE / "engine"))
    from documents import _preview_font

    # 1. Image with crisp Chinese + English text (code screenshot)
    im1 = Image.new("RGB", (800, 320), (255, 255, 255))
    d1 = ImageDraw.Draw(im1)
    d1.text((40, 40), "Scanfolio 图片识别测试", fill=(20, 30, 40), font=_preview_font(32))
    d1.text((40, 110), "Multimodal Image Pipeline OK", fill=(20, 30, 40), font=_preview_font(28))
    d1.text((40, 180), "函数名 gcd_recusion 与指针示例", fill=(20, 30, 40), font=_preview_font(26))
    im1.save(inbox / "code_shot.png", "PNG")

    # 2. Pure geometric diagram (no text) saved as JPEG
    im2 = Image.new("RGB", (600, 420), (245, 248, 252))
    d2 = ImageDraw.Draw(im2)
    d2.ellipse([80, 60, 260, 240], fill=(70, 130, 180), outline=(20, 40, 80), width=4)
    d2.rectangle([320, 120, 520, 320], fill=(220, 120, 80), outline=(80, 30, 20), width=4)
    d2.line([(260, 150), (320, 220)], fill=(30, 30, 30), width=5)
    im2.save(inbox / "circuit_diagram.jpg", "JPEG", quality=92)

    # 3. Transparent RGBA WebP image
    im3 = Image.new("RGBA", (500, 220), (0, 0, 0, 0))
    d3 = ImageDraw.Draw(im3)
    d3.rectangle([20, 20, 480, 200], fill=(255, 255, 255, 255), outline=(40, 80, 120, 255), width=3)
    d3.text((40, 80), "WebP Transparent Test", fill=(10, 20, 30, 255), font=_preview_font(28))
    im3.save(inbox / "alpha_card.webp", "WEBP")


def make_test_docs(inbox):
    (inbox / "notes.md").write_text(
        "# C 语言笔记\n\n"
        "## Q001 递归最大公约数\n\n"
        "使用欧几里得算法计算最大公约数，注意模板中的函数名为 `gcd_recusion`。\n\n"
        "```c\n"
        "#include <stdio.h>\n"
        "int gcd_recusion(int m, int n) {\n"
        "    return m % n == 0 ? n : gcd_recusion(n, m % n);\n"
        "}\n"
        "```\n\n"
        "## Q002 价目表格式化\n\n"
        "使用 `%8.2f` 右对齐输出双精度浮点数，保留两位小数。\n",
        encoding="utf-8",
    )
    (inbox / "qa.jsonl").write_text(
        json.dumps({"id": "Q010", "title": "圆柱体体积", "code": "v = PI * r * r * h;"}, ensure_ascii=False) + "\n"
        + json.dumps({"id": "Q011", "title": "鸡兔同笼", "answer": "15,15"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (inbox / "table.html").write_text(
        "<html><head><style>.x{color:red}</style><script>alert(1)</script></head>"
        "<body><h1>HTML 表格测试</h1><table><tr><th>编号</th><th>算法</th></tr>"
        "<tr><td>T01</td><td>快速排序 QuickSort</td></tr></table>"
        "<pre>printf(\"%8.2f\", val);</pre></body></html>",
        encoding="utf-8",
    )
    (inbox / "plain.txt").write_text(
        "纯文本导入测试\n\n这是一段普通文本，用来验证 TXT 直通向量化通道无需 OCR 即可秒级建库。\n",
        encoding="utf-8",
    )


def make_test_pdf(inbox):
    import pymupdf as pdf

    doc = pdf.open()
    pg = doc.new_page(width=595, height=842)
    # Dark blue badge with white text Q002 (tests white-on-dark preservation)
    pg.draw_rect(pdf.Rect(40, 40, 140, 74), color=(0.1, 0.25, 0.6), fill=(0.1, 0.25, 0.6))
    pg.insert_text((62, 63), "Q002", fontsize=16, color=(1, 1, 1))
    pg.insert_text((160, 63), "Native Technical PDF Test", fontsize=18, color=(0.05, 0.05, 0.05))
    # Code & repeated decimal 79.99999999999999
    pg.insert_textbox(
        pdf.Rect(40, 100, 550, 260),
        '#include <stdio.h>\n'
        'int main() {\n'
        '    double x = 79.99999999999999;\n'
        '    printf("%8.2f\\n", x);\n'
        '    return 0;\n'
        '}\n',
        fontsize=11,
        fontname="cour",
        color=(0, 0, 0),
    )
    # Hidden render_mode=3 text (MUST remain excluded!)
    pg.insert_text((40, 300), "HiddenSecretPayload", fontsize=12, render_mode=3)
    # Embedded raster figure
    pg.insert_image(pdf.Rect(40, 340, 260, 490), filename=str(inbox / "circuit_diagram.jpg"))
    doc.save(inbox / "tech_native.pdf")
    doc.close()


def main():
    with tempfile.TemporaryDirectory(prefix="sf-v22-") as tmp:
        root = Path(tmp)
        os.environ["SCANFOLIO_HOME"] = str(root)
        sys.path.insert(0, str(BASE / "engine"))

        import api, models, retrieval, worker
        assert api.HOME == worker.HOME == retrieval.DB.parent == root
        api.WEIGHTS = models.WEIGHTS = WEIGHTS

        api.INBOX.mkdir(parents=True, exist_ok=True)
        api.JOBS.mkdir(parents=True, exist_ok=True)
        api.save(root / "settings.json", dict(auto_index=False, auto_index_native=True, tesseract="", backup_dir=""))

        make_test_images(api.INBOX)
        make_test_docs(api.INBOX)
        make_test_pdf(api.INBOX)

        # 1. scan_doctor & scan_list multimodal discovery
        doc_info = api.run("scan_doctor", {})
        assert doc_info["version"] == "2.2.1"
        for ext in (".pdf", ".png", ".jpg", ".webp", ".md", ".txt", ".html", ".jsonl"):
            assert ext in doc_info["supported_formats"], f"missing {ext}"
        listed = api.run("scan_list", {})
        assert listed["file_count"] == 8, f"expected 8 files, got {listed['files']}"
        print("PASS 1/8: scan_doctor 2.2.1 & multimodal scan_list (8 files across PDF/PNG/JPG/WEBP/MD/JSONL/HTML/TXT)")

        # 2. Direct text documents (MD/JSONL/HTML/TXT) -> auto-indexed synchronously in seconds!
        r_docs = api.run("scan_prepare", dict(
            files=["notes.md", "qa.jsonl", "table.html", "plain.txt"],
            sync=True,
            tags=["notes"],
        ))
        assert r_docs["state"] == "ready", r_docs
        assert r_docs["coverage"]["coverage_ratio"] == 1.0
        assert (api.book(r_docs["job"]) / "run.log").stat().st_size > 0
        # Verify #include inside Markdown fence was NOT treated as a Markdown heading
        mf_docs = api.load(api.book(r_docs["job"]) / "manifest.json")
        md_blocks = [b for p in mf_docs["pages"] if p["source"] == "notes.md" for b in p["blocks"]]
        assert any(b.get("subtype") == "code" and "#include <stdio.h>" in b["text"] for b in md_blocks)
        assert not any(b.get("subtype") == "heading" and "include" in b["text"] for b in md_blocks)
        # Verify code-aware search (gcd_recusion & %8.2f) and HTML table search
        h1 = api.run("scan_search", dict(query="gcd_recusion", jobs=[r_docs["job"]], mode="keyword"))
        assert h1["hits"] and "gcd_recusion" in h1["hits"][0]["text"]
        h2 = api.run("scan_search", dict(query="QuickSort", jobs=[r_docs["job"]]))
        assert h2["hits"] and "QuickSort" in h2["hits"][0]["text"]
        h3 = api.run("scan_search", dict(query="Q010", jobs=[r_docs["job"]]))
        assert h3["hits"] and h3["hits"][0].get("item_id") == "Q010"
        print("PASS 2/8: MD/JSONL/HTML/TXT direct ingestion, code fences, HTML tables & code-token search")

        # 3. Multimodal images (PNG with text + pure JPG diagram + transparent RGBA WebP)
        r_img = api.run("scan_prepare", dict(
            files=["code_shot.png", "circuit_diagram.jpg", "alpha_card.webp"],
            review_mode="skip",
            sync=True,
            tags=["images"],
        ))
        assert r_img["state"] in ("ready", "ready_with_gaps"), r_img
        assert r_img["pages"] == 3
        # Verify pure diagram image is preserved as retrievable asset & searchable by filename stub
        assets_img = api.run("scan_assets", dict(job=r_img["job"], kind="image"))
        assert assets_img["count"] >= 1
        h_ocr = api.run("scan_search", dict(query="Multimodal Image", jobs=[r_img["job"]]))
        assert h_ocr["hits"] and h_ocr["hits"][0]["page"] == 1
        h_diag = api.run("scan_search", dict(query="circuit_diagram", jobs=[r_img["job"]]))
        assert h_diag["hits"] and h_diag["hits"][0]["page"] == 2
        h_webp = api.run("scan_search", dict(query="WebP Transparent", jobs=[r_img["job"]]))
        assert h_webp["hits"] and h_webp["hits"][0]["page"] == 3
        print("PASS 3/8: Multimodal images (PNG OCR + pure JPG diagram asset + RGBA WebP)")

        # 4. Trusted native PDF (white-on-dark badge Q002, code, 79.99999999999999, hidden text, embedded image, vector ordered.pdf!)
        r_pdf = api.run("scan_prepare", dict(
            files=["tech_native.pdf"],
            text_mode="native",
            sync=True,
            tags=["questions"],
        ))
        assert r_pdf["state"] == "ready", r_pdf
        assert r_pdf["coverage"]["coverage_ratio"] >= 0.95
        # Check vector ordered.pdf did NOT bloat 40x
        orig_sz = (api.INBOX / "tech_native.pdf").stat().st_size
        ord_sz = (api.book(r_pdf["job"]) / "ordered.pdf").stat().st_size
        assert ord_sz < orig_sz * 3 + 50_000, f"ordered.pdf bloated: {ord_sz} vs {orig_sz}"
        pg_txt = "\n".join(b.get("text", "") for b in api.run("scan_page", dict(job=r_pdf["job"], page=1))["blocks"])
        assert "Q002" in pg_txt, pg_txt
        assert "79.99999999999999" in pg_txt, f"repeated decimal lost: {pg_txt}"
        assert "scanf" not in pg_txt and "printf" in pg_txt
        assert "HiddenSecretPayload" not in pg_txt, "hidden text leaked!"
        pdf_assets = api.run("scan_assets", dict(job=r_pdf["job"], kind="image"))
        assert pdf_assets["count"] >= 1, "embedded figure not captured!"
        print(f"PASS 4/8: Native PDF fast path (coverage={r_pdf['coverage']['coverage_ratio']}, ordered.pdf={ord_sz}B vs orig={orig_sz}B, embedded image preserved)")

        # 5. Mixed multimodal book (Markdown + Image + PDF combined into ONE book)
        r_mix = api.run("scan_prepare", dict(
            files=["notes.md", "circuit_diagram.jpg", "tech_native.pdf"],
            text_mode="native",
            review_mode="skip",
            sync=True,
            tags=["solutions"],
            default_searchable=False,
            linked_jobs=[r_pdf["job"]],
        ))
        assert r_mix["state"] == "ready" and r_mix["pages"] >= 3
        print(f"PASS 5/8: Mixed multimodal book (MD + JPG + PDF -> {r_mix['pages']} pages, state={r_mix['state']})")

        # 6. Tag / default_searchable isolation (solutions must NOT leak into default search!)
        res_default = api.run("scan_search", dict(query="gcd_recusion", k=10))
        assert all(h["job"] != r_mix["job"] for h in res_default["hits"]), "default_searchable=False leaked!"
        res_sol_only = api.run("scan_search", dict(query="gcd_recusion", tags=["solutions"], k=5))
        assert res_sol_only["hits"] and all(h["job"] == r_mix["job"] for h in res_sol_only["hits"])
        res_excl = api.run("scan_search", dict(query="gcd_recusion", exclude_tags=["notes"], k=5))
        assert all(h["job"] != r_docs["job"] for h in res_excl["hits"])
        # Test scan_tag mutation
        tag_res = api.run("scan_tag", dict(job=r_pdf["job"], tags=["questions", "c-lang"], linked_jobs=[r_mix["job"]]))
        assert "c-lang" in tag_res["tags"] and r_mix["job"] in tag_res["linked_jobs"]
        print("PASS 6/8: Role tags, default_searchable isolation, exclude_tags & scan_tag")

        # 7. scan_coverage (book + page explain) & scan_reindex (single-page re-run)
        cov_book = api.run("scan_coverage", dict(job=r_pdf["job"]))
        assert cov_book["coverage"]["total_pages"] == 1
        cov_page = api.run("scan_coverage", dict(job=r_pdf["job"], page=1))
        assert cov_page["blocks"] and cov_page["native_direct"] is True
        re_res = api.run("scan_reindex", dict(job=r_pdf["job"], pages=[1], text_mode="auto"))
        assert re_res["state"] in ("ready", "ready_with_gaps")
        re_res2 = api.run("scan_reindex", dict(job=r_pdf["job"], pages=[1], text_mode="native"))
        assert re_res2["state"] == "ready"
        print("PASS 7/8: scan_coverage (book + page explain) & single-page scan_reindex")

        # 8. scan_export portable archive ZIP with SHA256 + isolated SQLite catalog
        exp = api.run("scan_export", dict(job=r_mix["job"], include_pdf=True))
        assert exp["verified"] and Path(exp["archive"]).is_file()
        with zipfile.ZipFile(exp["archive"]) as zf:
            names = set(zf.namelist())
            assert {"README.md", "validation.json", "catalog-v2.sqlite3", "SHA256.json"} <= names
        print(f"PASS 8/8: scan_export portable ZIP verified ({exp['bytes']:,} bytes, {exp['files']} files)")

    print("\nALL 8/8 SCANFOLIO 2.2.1 MULTIMODAL & ENGINE TESTS PASSED!")


if __name__ == "__main__":
    main()
