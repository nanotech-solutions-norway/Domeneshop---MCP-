"""Synthetic PIP mapping. No provider or credentials."""
import hashlib
import io
import stat
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts")] + sys.path):
    import pip_host_readback as pip


DATA = b"redaction-canary\n"
REF = hashlib.sha256(DATA).hexdigest()


class Remote:
    def __init__(self, wrapper=""):
        self.files = {pip.PIP + "/" + wrapper + rel: DATA for rel in pip.CANDIDATE}
        self.files[pip.PIP + "/.htaccess"] = DATA
        self.files[pip.PIP + "/unrelated.env"] = DATA
        self.opened = []
        self.links = set()

    def listdir_iter(self, root, read_aheads):
        assert root == pip.PIP and read_aheads == 1
        yield SimpleNamespace(st_mode=stat.S_IFREG, filename="do-not-print")

    def normalize(self, path):
        return path

    def lstat(self, path):
        assert path == "/www" or path == pip.PIP or path.startswith(pip.PIP + "/")
        if path in self.links:
            return SimpleNamespace(st_mode=stat.S_IFLNK)
        if path in self.files:
            return SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(self.files[path]), st_mtime=1)
        if any(PurePosixPath(path) in PurePosixPath(f).parents for f in self.files):
            return SimpleNamespace(st_mode=stat.S_IFDIR)
        raise FileNotFoundError(path)

    def open(self, path, mode, bufsize):
        assert mode == "rb" and not path.endswith(".env")
        self.opened.append(path)
        f = io.BytesIO(self.files[path])
        f.stat = lambda: self.lstat(path)
        return f


class Mapping(unittest.TestCase):
    def inspect(self, remote):
        refs = dict.fromkeys(pip.CANDIDATE, REF)
        with patch.dict(pip.CANDIDATE, refs), patch.dict(pip.ROOT_RULE, {".htaccess": REF}):
            with redirect_stdout(io.StringIO()) as output:
                result = pip.reconcile(remote)
        log = output.getvalue()
        for value in [REF, "redaction-canary", "do-not-print", pip.PIP, "unrelated.env"]:
            self.assertNotIn(value, log)
        return result, log

    def test_layouts(self):
        for wrapper in ("", "pip-runtime/"):
            r = Remote(wrapper)
            ok, log = self.inspect(r)
            self.assertTrue(ok)
            self.assertEqual(len(r.opened), 10)
            self.assertEqual(log.count("member "), 9)

    def test_flat(self):
        r = Remote()
        r.files = {pip.PIP + "/" + name: DATA for name in (".htaccess", "fixture.php", "health.php")}
        ok, log = self.inspect(r)
        self.assertFalse(ok)
        self.assertIn("member health exact 7", log)
        self.assertIn("member fixture exact 7", log)
        self.assertIn("member public_rule absent", log)
        self.assertEqual(len(r.opened), 3)

    def test_duplicate(self):
        r = Remote()
        r.files[pip.PIP + "/health.php"] = DATA
        ok, log = self.inspect(r)
        self.assertFalse(ok)
        self.assertIn("health ambiguous", log)
        self.assertFalse(any(path.endswith("/health.php") for path in r.opened))

    def test_symlink(self):
        r = Remote()
        r.links.add(pip.PIP + "/services")
        ok, log = self.inspect(r)
        self.assertFalse(ok)
        self.assertIn("auth unverified", log)
        self.assertFalse(any("/services/" in path for path in r.opened))

    def test_line_endings(self):
        r = Remote()
        for data, expected in [(b"redaction-canary\r\n", "eol_only"),
                               (b"redaction-canary \n", "different")]:
            r.files[pip.PIP + "/.htaccess"] = data
            ok, log = self.inspect(r)
            self.assertFalse(ok)
            self.assertIn("root_rule " + expected, log)

    def test_known_repository_rule(self):
        with patch.object(pip, "ROOT_LF", REF):
            self.assertEqual(pip.classify(Remote(), ".htaccess", "other", True), "repository_lf")

    def test_no_escape(self):
        for name in ["../outside", "/outside"]:
            with self.assertRaises(ValueError):
                pip.probe(Remote(), name, {})

    def test_directory_ceiling(self):
        r = Remote()
        r.listdir_iter = lambda *a, **k: iter([SimpleNamespace(st_mode=0)] * 257)
        with self.assertRaises(ValueError):
            self.inspect(r)
        self.assertFalse(r.opened)
