"""No-network regression for the lightweight Windows installer."""
import base64
from contextlib import redirect_stdout
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import online
import setup


class Reply(io.BytesIO):
    def __init__(self, body, span=None):
        super().__init__(body)
        self.status = 206 if span else 200
        self.headers = {"Content-Length": str(len(body))}
        if span:
            self.headers["Content-Range"] = f"bytes {span}/{online.ARCHIVE_SIZE}"

    def getheader(self, name):
        return self.headers.get(name)


class OnlineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "test home"
        self.base = Path(tmp.name) / "source"
        self.base.mkdir()
        self.cache = self.home / "cache/installer"
        self.raw = b"verified" * 200
        self.wheel = online.Item("demo-1-py3-none-any.whl",
                                hashlib.sha256(self.raw).hexdigest(), 1000, len(self.raw),
                                len(self.raw), record="demo-1.dist-info/RECORD", blake2="ab"*32)
        self.encoded = zlib.compress(self.raw, wbits=-15)
        self.model = online.Item("layout.onnx", self.wheel.sha, 100, len(self.encoded),
                                 len(self.raw), model="test/resolve/revision/model")

    def prepare(self, items, check=False):
        with patch.object(online, "inventory", return_value=items), redirect_stdout(io.StringIO()):
            return online.prepare(self.base, self.home, {}, None, check)

    def test_real_manifest(self):
        for minor in (11, 12, 13, 14):
            with self.subTest(minor=minor):
                version = f"3.{minor}"
                lock = setup.locked_requirements(version)
                self.assertEqual(34, len(lock))
                items = online.inventory(setup.BASE, setup.MODELS, lock)
                self.assertEqual(37, len(items))
                specific = [i.name for i in items if "-cp3" in i.name and "-abi3-" not in i.name]
                self.assertEqual(8, len(specific))
                self.assertTrue(all(f"-cp3{minor}-cp3{minor}-" in n for n in specific))
                groups = list(online.groups(items))
                self.assertLessEqual(len(groups), 2)
                self.assertEqual(items, [item for group in groups for item in group])
        (self.base / "online.json").write_text("{}")
        with self.assertRaises(ValueError):
            online.inventory(self.base, setup.MODELS, setup.locked_requirements())

    def test_runtime_selection(self):
        for v in ("3.11", "3.12", "3.13", "3.14"):
            self.assertEqual(v, setup.validate_runtime(v, "cpython", "win-amd64", False))
        for invalid in (("3.10", "cpython", "win-amd64", False),
                        ("3.15", "cpython", "win-amd64", False),
                        ("3.13", "cpython", "win-amd64", True),
                        ("3.12", "cpython", "win32", False),
                        ("3.11", "pypy", "win-amd64", False)):
            with self.assertRaises(ValueError):
                setup.validate_runtime(*invalid)

    def test_check_is_read_only(self):
        with patch.object(online, "request") as net:
            self.prepare([self.wheel, self.model], check=True)
            net.assert_not_called()
        self.assertFalse(self.home.exists())

    def test_local_sources_and_installed_files(self):
        installed = self.home / "weights" / self.model.name
        installed.parent.mkdir(parents=True)
        installed.write_bytes(self.raw)
        local = self.base / "wheels" / self.wheel.name
        local.parent.mkdir()
        local.write_bytes(self.raw)
        site = self.home / "venv/Lib/site-packages"
        record = site / self.wheel.record
        record.parent.mkdir(parents=True)
        h = base64.urlsafe_b64encode(hashlib.sha256(self.raw).digest()).decode().rstrip("=")
        record.write_text(f"demo.py,sha256={h},1600\n")
        chosen = replace(self.wheel, tree=hashlib.sha256(f"demo.py\tsha256={h}\n".encode()).hexdigest())
        with patch.object(online, "request") as net:
            self.assertEqual({chosen.name: local}, self.prepare([chosen, self.model]))
            (site / "demo.py").write_bytes(self.raw)
            self.assertEqual({}, self.prepare([chosen, self.model]))
            (site / "demo.py").write_bytes(b"x"*1600)
            self.assertEqual({chosen.name: local}, self.prepare([chosen, self.model]))
            net.assert_not_called()

    def test_github_only_missing_then_reuse(self):
        cache_file = self.cache / "wheels" / self.wheel.name
        cache_file.parent.mkdir(parents=True)
        cache_file.write_bytes(self.raw)
        span = f"100-{99 + len(self.encoded)}"
        with patch.object(online, "request", return_value=Reply(self.encoded, span)) as net:
            for _ in range(2):
                result = self.prepare([self.model, self.wheel])
                self.assertEqual(result[self.model.name].read_bytes(), self.raw)
            net.assert_called_once_with(online.GITHUB, span)

    def test_partial_group_keeps_first_file_on_disconnect(self):
        second = replace(self.wheel, start=100+len(self.encoded)+12)
        span = f"100-{second.start+second.size-1}"
        first = Reply(self.encoded + bytes(12) + self.raw[:4], span)
        with patch.object(online, "request", side_effect=[first, Reply(self.raw)]) as net:
            paths = self.prepare([self.model, second])
            self.assertEqual(2, len(paths))
            self.assertEqual(net.call_args_list[1].args, (second.mirrors()[0],))
        self.assertFalse(list(self.cache.rglob("*.part")))

    def test_invalid_range_wrong_hash_then_good_mirror(self):
        # An intermediary returning HTTP 200 for a range must not cause a full ZIP download.
        replies = [Reply(b"wrong range"), Reply(b"x"*len(self.raw)), Reply(self.raw)]
        with patch.object(online, "request", side_effect=replies) as net:
            paths = self.prepare([self.wheel])
            self.assertEqual(paths[self.wheel.name].read_bytes(), self.raw)
            self.assertEqual([c.args[0] for c in net.call_args_list],
                             [online.GITHUB, *self.wheel.mirrors()[:2]])

    def test_failure_never_replaces_destination(self):
        dest = self.cache / "weights" / self.model.name
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b"old")
        replies = [TimeoutError(), Reply(b"x"*len(self.raw)), Reply(b"incomplete")]
        with patch.object(online, "request", side_effect=replies), self.assertRaises(OSError):
            self.prepare([self.model])
        self.assertEqual(dest.read_bytes(), b"old")
        self.assertFalse(list(self.cache.rglob("*.part")))


if __name__ == "__main__":
    unittest.main()
