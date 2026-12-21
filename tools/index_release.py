"""Build the byte-range map for an already verified Scanfolio offline release."""
import csv
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import zipfile

ARCHIVE_SHA = "739ebc8d5c586ddefdf86aafc5badae953bda4a6c40e9e854b5adbbdce96d481"


def build(archive):
    entries = {}
    with archive.open("rb") as f, zipfile.ZipFile(archive) as z:
        if hashlib.file_digest(f, "sha256").hexdigest() != ARCHIVE_SHA:
            raise ValueError("Expected the published 2.1.0 Windows offline ZIP")
        for item in z.infolist():
            if not item.filename.startswith(("scanfolio/weights/", "scanfolio/wheels/")):
                continue
            f.seek(item.header_offset + 26)
            start = item.header_offset + 30 + sum(struct.unpack("<HH", f.read(4)))
            name = Path(item.filename).name
            wheel = name.endswith(".whl")
            if item.compress_type != (zipfile.ZIP_STORED if wheel else zipfile.ZIP_DEFLATED):
                raise ValueError(name)
            data = dict(start=start, packed=item.compress_size, size=item.file_size)
            if wheel:
                raw = z.read(item)
                data["blake2"] = hashlib.blake2b(raw, digest_size=32).hexdigest()
                with zipfile.ZipFile(io.BytesIO(raw)) as wh:
                    record, = [p for p in wh.namelist() if p.endswith(".dist-info/RECORD")]
                    rows = csv.reader(io.StringIO(wh.read(record).decode("utf8")))
                    listed = sorted(f"{p}\t{h}\n" for p, h, _ in rows if h)
                    data["record"] = record
                    data["tree"] = hashlib.sha256("".join(listed).encode()).hexdigest()
            entries[name] = data
    if len(entries) != 37:
        raise ValueError("Wrong dependency count")
    return (json.dumps(entries, indent=2) + "\n").encode("ascii")


if __name__ == "__main__":
    payload = build(Path(sys.argv[1]))
    (Path(__file__).resolve().parents[1] / "online.json").write_bytes(payload)
    print("INDEX_SHA =", hashlib.sha256(payload).hexdigest())
