"""Layout detection, masked text extraction and text-only E5."""

from api import WEIGHTS, require, setting
from functools import lru_cache
import contextlib, os, math, sys, subprocess
import numpy as np
import onnxruntime as ort
from PIL import Image

ort.disable_telemetry_events()
THREADS = min(4, os.cpu_count() or 1)


PROVIDERS = {"cpu": "CPUExecutionProvider", "dml": "DmlExecutionProvider",
             "cuda": "CUDAExecutionProvider"}


def session(name):
    requested = setting().get("provider", "cpu")
    require(requested in ("auto", "cpu", "dml", "cuda"), "provider 仅允许 cpu、dml、cuda 或 auto")
    order = ["cuda", "dml"] if requested == "auto" else [requested]
    for key in order:
        if key != "cpu" and PROVIDERS[key] in ort.get_available_providers():
            try:
                # ORT can print native provider fallback diagnostics to stdout.
                with contextlib.redirect_stdout(sys.stderr):
                    engine = open_model(name, key)
                if PROVIDERS[key] in engine.get_providers():
                    return engine
            except Exception as exc:
                print(f"{name} {key} 初始化失败：{exc}", file=sys.stderr)
    return open_model(name, "cpu")


def open_model(name, key):
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = THREADS
    opt.inter_op_num_threads = 1
    opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
    if key == "dml":
        opt.enable_mem_pattern = False
        opt.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    order = [PROVIDERS[key]]
    if key != "cpu":
        order.append(PROVIDERS["cpu"])
    return ort.InferenceSession(str(WEIGHTS / name), opt, providers=order)


def provider_info():
    requested = setting().get("provider", "cpu")
    info = dict(requested=requested, available=ort.get_available_providers(), effective={}, warnings=[])
    for name in ("layout.onnx", "embed.onnx"):
        try:
            current = session(name).get_providers()
            info["effective"][name] = current
            if requested in ("dml", "cuda") and PROVIDERS[requested] not in current:
                info["warnings"].append(f"{name} 未能启用 {requested}，已回退 CPU")
        except Exception as exc:
            info["warnings"].append(f"{name} 无法加载：{str(exc)[:250]}")
    return info


@lru_cache(1)
def detector():
    return session("layout.onnx")


def detect(im, *, first_page=False, code_as_text=True, table_as_text=True, image_input=False):
    w, h = im.size
    small = im.resize((800, 800), Image.Resampling.BICUBIC)
    x = np.asarray(small, np.float32).transpose(2, 0, 1)[None] / 255
    raw = detector().run(
        ["fetch_name_0"],
        {
            "image": x,
            "im_shape": np.float32([[800, 800]]),
            "scale_factor": np.float32([[800 / h, 800 / w]]),
        },
    )[0]
    result = []
    # The detector can assign both "header" and "document title" to the
    # same cover box. Rescue only these first-page title candidates.
    headers = {tuple(row[2:6]) for row in raw if first_page and row[0] == 12
               and row[1] >= 0.5 and row[4] - row[2] > w * 0.35 and row[5] - row[3] > h * 0.025}
    contents = [r[2:6] for r in raw if r[0] == 4 and r[1] >= 0.4]
    equations = [r[2:6] for r in raw if r[0] == 15 and r[1] >= 0.2]
    for cls, score, x1, y1, x2, y2, order in sorted(raw, key=lambda r: r[6]):
        subtype = None
        # PP-DocLayoutV3:
        # 1=algorithm, 21=table, 5=display_formula, 11=formula_number, 15=inline_formula
        if cls in (5, 11, 15):
            kind = "formula"
        elif cls == 1 and code_as_text:
            kind = "text"
            subtype = "code"
        elif cls == 21 and table_as_text:
            kind = "text"
            subtype = "table"
        elif cls in (1, 3, 9, 13, 14, 20, 21):
            kind = "image"
        elif cls in (0, 2, 4, 6, 7, 10, 17, 18, 19, 22, 23, 24):
            kind = "text"
        else:  # ignore running headers, footers and page numbers
            continue
        # Ignore ultra-thin decorative divider lines misclassified as header_image (cls 13)
        bw, bh = x2 - x1, y2 - y1
        if cls == 13 and (bw < 14 or bh < 14 or max(bw, bh) / max(1.0, min(bw, bh)) > 25):
            continue
        if kind == "text":
            threshold = 0.32 if subtype in ("code", "table") else 0.4
        elif cls == 15:
            # Raise inline_formula threshold so C/code operators aren't falsely masked
            threshold = 0.38
        else:
            threshold = 0.20
        if cls == 6 and (x1, y1, x2, y2) in headers:
            threshold = 0.18
        # Protect adjacent, aligned rows of a contents-page equation column.
        if (cls == 15 and 0.065 <= score < threshold
                and any(l <= x1 < x2 <= r and t <= y1 < y2 <= b for l, t, r, b in contents)
                and any(abs(l - x1) < w * 0.008 and abs(t - y1) < 2.5 * (y2 - y1)
                        and abs(t - y1) > 0.6 * (y2 - y1) for l, t, r, b in equations)):
            threshold = 0.065
        if score < threshold:
            continue
        pad = max(3, round(min(w, h) * (0.003 if kind == "text" else 0.007)))
        box = [
            max(0, math.floor(x1) - pad),
            max(0, math.floor(y1) - pad),
            min(w, math.ceil(x2) + pad),
            min(h, math.ceil(y2) + pad),
        ]
        if box[0] >= box[2] or box[1] >= box[3]:
            continue
        entry = dict(kind=kind, box=box, score=round(float(score), 3), label=int(cls))
        if subtype:
            entry["subtype"] = subtype
        result.append(entry)
    # Deduplicate heavily overlapping image boxes of the same region (e.g. cls 3 + cls 14)
    deduped = []
    for b in result:
        if b["kind"] == "image":
            x0, y0, x1, y1 = b["box"]
            area = max(1, (x1 - x0) * (y1 - y0))
            dup = False
            for prev in deduped:
                if prev["kind"] != "image":
                    continue
                px0, py0, px1, py1 = prev["box"]
                ix = max(0, min(x1, px1) - max(x0, px0))
                iy = max(0, min(y1, py1) - max(y0, py0))
                inter = ix * iy
                union = area + max(1, (px1 - px0) * (py1 - py0)) - inter
                if union > 0 and inter / union >= 0.75:
                    if b["score"] > prev["score"]:
                        prev.update(b)
                    dup = True
                    break
            if dup:
                continue
        deduped.append(b)
    result = deduped
    # Multimodal image inputs: if no regions or no image region on a pure visual image,
    # ensure the full image is preserved cleanly as an asset (non-masking so fallback OCR can run).
    if image_input:
        has_text = any(b["kind"] == "text" for b in result)
        has_image = any(b["kind"] == "image" for b in result)
        if not result or (not has_text and not has_image):
            result.append(dict(kind="image", box=[0, 0, w, h], score=1.0, label=14,
                               full_image=True, non_masking=True))
    return result


@lru_cache(1)
def reader():
    from rapidocr import RapidOCR
    import cv2

    cv2.setNumThreads(1)
    return RapidOCR(
        params={
            "Global.log_level": "error",
            "Global.use_cls": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": THREADS,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Det.limit_type": "max",
        }
    )


def recognize_with_score(im, lang):
    if lang != "zh_en":
        from io import BytesIO
        from inputs import language

        language(lang, check=False)
        buf = BytesIO()
        im.save(buf, format="PNG")
        res = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", lang, "--psm", "6", "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            check=True,
            timeout=120,
        )
        lines, scores = {}, []
        for row in res.stdout.decode("utf8").splitlines()[1:]:
            cells = row.split("\t", 11)
            if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
                lines.setdefault(tuple(cells[1:5]), []).append(cells[11])
                scores.append(float(cells[10]) / 100)
        text = "\n".join(" ".join(words) for words in lines.values())
        return text, round(sum(scores) / len(scores), 3) if scores else 0
    result = reader()(np.asarray(im)[:, :, ::-1].copy(), use_cls=False)
    text = "\n".join(
        text
        for text, score in zip(result.txts or (), result.scores or ())
        if score >= 0.5
    ).strip()
    return text, round(float(np.mean(result.scores)), 3) if result.scores else 0


def masked_text(im, blocks, ocr=None, *, lang="zh_en", native=None):
    # Apply EVERY exclusion before any OCR, even when boxes overlap or are nested.
    # Full-page non-masking image records (e.g. pure screenshots/photos) do not mask text.
    white = None
    for i, b in enumerate(blocks):
        if b["kind"] != "text":
            continue
        if b.get("method") == "direct_text" and b.get("text"):
            continue
        if native and i in native:
            b.update(text=native[i], method="text_layer")
            continue
        if white is None:
            white = im.copy()
            for area in blocks:
                if area["kind"] != "text" and not area.get("non_masking"):
                    white.paste((255, 255, 255), tuple(area["box"]))
        patch = white.crop(b["box"])
        b.update(text="", method="empty")
        if min(patch.size) >= 6 and patch.convert("L").getextrema()[0] < 220:
            b["method"] = "ocr"
            if ocr is not None:
                b["text"] = ocr(patch)
            else:
                b["text"], b["confidence"] = recognize_with_score(patch, lang)


@lru_cache(1)
def encoder():
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(WEIGHTS / "tokenizer.json"))
    tok.enable_truncation(max_length=512)
    tok.enable_padding(pad_id=1, pad_token="<pad>")
    return tok, session("embed.onnx")


def vectors(texts, query=False):
    tok, model = encoder()
    rows = tok.encode_batch([("query: " if query else "passage: ") + s for s in texts])
    ids = np.asarray([row.ids for row in rows], np.int64)
    mask = np.asarray([row.attention_mask for row in rows], np.int64)
    features = model.run(
        None,
        dict(input_ids=ids, attention_mask=mask, token_type_ids=np.zeros_like(ids)),
    )[0]
    v = (features * mask[..., None]).sum(1) / mask.sum(1)[:, None]
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    require(np.isfinite(v).all(), "向量包含异常数值")
    return v.astype(np.float32)
