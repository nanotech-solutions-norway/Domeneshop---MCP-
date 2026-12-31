"""Synthetic SFTP surface. No credentials, network or customer data."""
import hashlib
import io
import json
import runpy
import stat
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

m = SimpleNamespace(**runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/conta98_inventory.py")))
DATA = b"synthetic marker"
HASH = hashlib.sha256(DATA).hexdigest()
KILL = m.STORAGE + "/write-kill-switch.json"
MANIFEST = m.BACKUP + "/rollback-evidence.json"


class Fixture:
    def __init__(self):
        self.files = {KILL: b'{"globalBlocked":true}'}
        self.opened = []
        self.links = set()
        self.targets = {}
        for root, entries in ((m.base.CM, m.base.BRIDGE), (m.base.APP, m.EXPECTED)):
            for name in entries:
                self.files[root + "/" + name] = DATA
        self.targets[m.NEW_TARGET] = {"existed": False}
        for name in m.PRIOR:
            self.files[m.BACKUP + "/" + name] = DATA
            self.targets[name] = dict(existed=True, mode=420, sha256=HASH)
        for name in ("conta_config.local.php", "write-kill-switch.json"):
            self.files[m.BACKUP + "/" + name] = b"metadata only"
        self.record = dict(classification="CONTA_PRODUCTION_FAIL_CLOSED_PREDEPLOYMENT_BACKUP",
                           source_commit=m.SOURCE, candidate_hashes=m.EXPECTED,
                           candidate_file_count=19, server_config_backed_up=True,
                           kill_switch_backed_up=True, targets=self.targets)

    def lstat(self, path):
        if path in self.links:
            mode = stat.S_IFLNK
        elif path in self.files:
            mode = stat.S_IFREG | 0o600
        elif any(f.startswith(path + "/") for f in self.files):
            mode = stat.S_IFDIR
        else:
            raise FileNotFoundError
        return SimpleNamespace(st_mode=mode, st_size=len(self.files.get(path, b"")), st_mtime=1)

    def normalize(self, path):
        return path

    def open(self, path, mode, bufsize):
        if mode != "rb" or self.files[path] == b"metadata only":
            raise AssertionError("scope")
        self.opened.append(path)
        handle = io.BytesIO(self.files[path])
        handle.stat = lambda: self.lstat(path)
        return handle


class Inventory(unittest.TestCase):
    def setUp(self):
        for group in (m.base.BRIDGE, m.EXPECTED, m.PRIOR):
            ctx = patch.dict(group, dict.fromkeys(group, HASH))
            ctx.start()
            self.addCleanup(ctx.stop)
        self.f = Fixture()

    def check_state(self):
        self.f.files[MANIFEST] = json.dumps(self.f.record).encode()
        with redirect_stdout(io.StringIO()) as out:
            self.assertTrue(m.inspect(self.f))
        for private in (HASH, DATA.decode(), m.base.APP, m.BACKUP):
            self.assertNotIn(private, out.getvalue())
        self.assertEqual(self.f.opened.count(KILL), 2)

    def test_complete(self):
        self.check_state()

    def test_missing_required_prior_file(self):
        self.f.targets["app/Config.php"] = {"existed": False}
        del self.f.files[m.BACKUP + "/app/Config.php"]
        with self.assertRaises(ValueError):
            self.check_state()

    def test_changed_backup_and_manifest(self):
        name = "app/Config.php"
        self.f.files[m.BACKUP + "/" + name] = b"replacement"
        self.f.targets[name]["sha256"] = hashlib.sha256(b"replacement").hexdigest()
        with self.assertRaises(ValueError):
            self.check_state()
        self.assertNotIn(m.BACKUP + "/" + name, self.f.opened)

    def test_wrong_absent_target(self):
        self.f.targets[m.NEW_TARGET], self.f.targets["app/Config.php"] = (
            self.f.targets["app/Config.php"], self.f.targets[m.NEW_TARGET])
        with self.assertRaises(ValueError):
            self.check_state()

    def test_no_unexpected_backup_reads(self):
        self.check_state()
        self.assertEqual(sorted(p for p in self.f.opened if p.startswith(m.BACKUP + "/")),
                         sorted([MANIFEST, MANIFEST] + [m.BACKUP + "/" + k for k in m.PRIOR]))

    def test_marker_presence(self):
        for name in ("production-authorization.json", "approved-release-manifest.json"):
            self.f = Fixture()
            self.f.files[m.STORAGE + "/" + name] = DATA
            with self.assertRaises(ValueError):
                self.check_state()
            self.assertEqual(self.f.opened, [KILL])

    def test_switch(self):
        for value in (b'{"globalBlocked":1}', b'{"globalBlocked":false,"globalBlocked":true}', b'{}'):
            self.f.files[KILL] = value
            with self.assertRaises(ValueError):
                self.check_state()

    def test_bad_files(self):
        for root in (m.base.APP, m.BACKUP):
            self.f = Fixture()
            self.f.files[root + "/app/Config.php"] = b"changed"
            with self.assertRaises(ValueError):
                self.check_state()

    def test_symlink(self):
        self.f.links.add(m.BACKUP + "/app")
        with self.assertRaises(ValueError):
            self.check_state()

    def test_extra_target(self):
        self.f.targets["../other"] = {"existed": False}
        with self.assertRaises(ValueError):
            self.check_state()

    def test_missing_config_backup(self):
        del self.f.files[m.BACKUP + "/conta_config.local.php"]
        with self.assertRaises(FileNotFoundError):
            self.check_state()

    def test_permission_error_is_not_absence(self):
        original = self.f.lstat

        def denied(path):
            if path.endswith("authorization.json"):
                raise PermissionError
            return original(path)

        self.f.lstat = denied
        with self.assertRaises(PermissionError):
            self.check_state()
