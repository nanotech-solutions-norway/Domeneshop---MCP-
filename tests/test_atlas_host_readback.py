"""Offline tests with synthetic file handles and no network."""
import hashlib
import io
import os
import logging
import runpy
import stat
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

m = SimpleNamespace(**runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/atlas_host_readback.py")))
DATA = b"private synthetic marker"
DIGEST = hashlib.sha256(DATA).hexdigest()


def attr(mode=stat.S_IFREG):
    return SimpleNamespace(st_mode=mode, st_size=len(DATA), st_mtime=1)


class Fake:
    def __init__(self, base=m.PIP):
        self.files = {root + "/" + p for root, manifest in (
            (m.CM, m.BRIDGE), (m.APP, m.CONTA), (m.PIP, m.ROOT_RULE), (base, m.CANDIDATE)
        ) for p in manifest}
        self.opened = []
        self.dirs = {str(d) for f in self.files for d in Path(f).parents}

    def lstat(self, path):
        if path in self.dirs:
            return attr(stat.S_IFDIR)
        if path in self.files:
            return attr()
        raise FileNotFoundError(path)

    def normalize(self, path):
        return path

    def open(self, path, mode, bufsize):
        if mode != "rb" or path not in self.files:
            raise AssertionError("unexpected file access")
        self.opened.append(path)
        handle = io.BytesIO(DATA)
        handle.stat = attr
        return handle


class TestInspection(unittest.TestCase):
    def test_exact_and_wrapped(self):
        for base in [m.PIP, m.PIP + "/pip-runtime"]:
            f = Fake(base)
            with redirect_stdout(io.StringIO()) as output:
                self.assertFalse(m.inspect(f))
            self.assertEqual(len(f.opened), 31)
            self.assertIn("candidate match 0 different 9 unverified 0", output.getvalue())
            for private in [DATA.decode(), DIGEST, m.PIP, m.APP, "index.php"]:
                self.assertNotIn(private, output.getvalue())

    def test_match_and_missing(self):
        f = Fake()
        self.assertEqual(m.compare(f, m.CM, "index.php", DIGEST), "match")
        f.files.remove(m.CM + "/index.php")
        self.assertEqual(m.compare(f, m.CM, "index.php", DIGEST), "unverified")

    def test_path_refusal(self):
        f = Fake()
        for path in ("../index.php", "/index.php"):
            with self.assertRaises(ValueError):
                m.compare(f, m.CM, path, DIGEST)
        f.normalize = lambda path: "/elsewhere"
        with self.assertRaises(ValueError):
            m.inspect(f)
        self.assertFalse(f.opened)

    def test_links_size_and_drift(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFDIR):
            with self.assertRaises(ValueError):
                m.metadata(attr(mode))
        info = attr()
        info.st_size = m.LIMIT + 1
        with self.assertRaises(ValueError):
            m.metadata(info)
        f = Fake()
        original = f.open
        def changed(*args, **kwargs):
            handle = original(*args, **kwargs)
            handle.stat = lambda: SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(DATA), st_mtime=2)
            return handle
        f.open = changed
        with self.assertRaises(ValueError):
            m.compare(f, m.CM, "index.php", DIGEST)

    def test_ambiguous_layout(self):
        f = Fake()
        f.dirs.update(Fake(m.PIP + "/pip-runtime").dirs)
        with redirect_stdout(io.StringIO()) as output:
            self.assertFalse(m.inspect(f))
        self.assertIn("candidate match 0 different 0 unverified 9", output.getvalue())
        self.assertEqual(len(f.opened), 22)

    def test_wrong_host_before_password(self):
        transport = MagicMock()
        key = transport.get_remote_server_key.return_value
        key.get_name.return_value = "ecdsa-sha2-nistp256"
        key.asbytes.return_value = b"other public key"
        with self.assertRaises(ValueError):
            m.connect(transport, MagicMock())
        transport.auth_password.assert_not_called()

    def test_missing_gates(self):
        self.addCleanup(logging.disable, logging.root.manager.disable)
        with patch.dict(os.environ, {}, clear=True), patch("socket.create_connection") as sock:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(m.main(), 2)
            sock.assert_not_called()
