"""Fresh install check. Feeds a test double exactly the pixels OCR would see."""

import os, sys
from pathlib import Path

home = Path(sys.argv[1]).absolute()
os.environ["SCANFOLIO_HOME"] = str(home)
sys.path.insert(0, str(home / "engine"))
from PIL import Image
import numpy as np
from models import detector, reader, vectors, masked_text
from worker import passages
from api import run

assert len(detector().get_inputs()) == 3
assert reader() is not None
a = vectors(["电路能量转换", "信号的采样"])
assert a.shape == (2, 384) and np.allclose(np.linalg.norm(a, axis=1), 1, atol=1e-4)
im = Image.new("RGB", (100, 80), "black")
blocks = [
    dict(kind="text", box=[0, 0, 100, 80]),
    dict(kind="formula", box=[4, 3, 33, 43]),
    dict(kind="image", box=[28, 5, 75, 61]),
]
calls = []


def inspect(patch):
    calls.append(1)
    assert patch.getpixel((99, 79)) == (0, 0, 0)
    for b in blocks[1:]:
        assert np.all(np.asarray(patch.crop(b["box"])) == 255)
    return "测试正文"


masked_text(im, blocks, inspect)
assert len(calls) == 1 and all("text" not in b for b in blocks[1:])
assert (
    list(passages(dict(blocks=blocks, source="sample", original=2), 1))[0]["text"]
    == "测试正文"
)
for bad in ["../example.pdf", "/tmp/bad.pdf", "C:\\test.pdf", "bad.exe"]:
    try:
        run("scan_prepare", dict(files=[bad]))
    except ValueError:
        continue
    raise AssertionError("outside path accepted")
print("OK: layout / OCR / E5-384 / exclusion masks / path checks")
