"""Synthetic fixed-path inspection tests."""
import hashlib
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts")] + sys.path):
    import pip_source_identity as identity
    try:
        from .test_pip_host_readback import Remote
    except ImportError:
        from test_pip_host_readback import Remote


class Identity(unittest.TestCase):
    def setUp(self):
        self.remote = Remote()
        self.root = identity.PIP + "/"
        self.paths = [self.root + name for name in
                      (".htaccess", "config/.htaccess", "health.php", "fixture.php")]
        self.data = b"private-canary " + b" ".join(identity.MARKERS.values())
        self.remote.files.update(dict.fromkeys(self.paths, self.data))
        self.remote.files[self.root + "config/pip_config.local.php"] = b"forbidden"

    def test_scope_and_redaction(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(identity.inspect_identity(self.remote))
        self.assertEqual(self.remote.opened, self.paths)
        log = output.getvalue()
        self.assertEqual(log.count("literal_found"), 2 * len(identity.MARKERS))
        self.assertIn("runtime_unverified HOLD", log)
        self.assertEqual(log.count("reference_different"), 4)
        for value in [*self.data.decode().split(), self.root, hashlib.sha256(self.data).hexdigest()]:
            self.assertNotIn(value, log)

    def test_reference_and_unknown(self):
        digest = hashlib.sha256(b"unknown version").hexdigest()
        self.remote.files[self.paths[-1]] = b"unknown version"
        with patch.dict(identity.TARGETS, fixture=("fixture.php", digest)):
            with redirect_stdout(io.StringIO()) as output:
                identity.inspect_identity(self.remote)
        self.assertIn("fixture reference_exact", output.getvalue())
        self.assertIn("fixture scaffold unknown", output.getvalue())

    def test_guard(self):
        for data, expected in [(b"Require all denied\r\n", "modern_deny_pattern"),
                               (b"Order allow,deny\nDeny from all", "legacy_deny_pattern"),
                               (b"Require all denied\nRequire all granted", "unverified"),
                               (b"# Require all denied", "unverified"),
                               (b"Options -Indexes", "unverified")]:
            self.assertEqual(identity.guard_pattern(data), expected)

    def test_block_links_and_partial_output(self):
        for path in [self.root + "config", *self.paths]:
            self.remote.links = {path}
            with redirect_stdout(io.StringIO()) as output, self.assertRaises(ValueError):
                identity.inspect_identity(self.remote)
            self.assertEqual(output.getvalue(), "")

    def test_redirect_and_changed_handle(self):
        with patch.object(self.remote, "normalize", return_value="/other"):
            with self.assertRaises(ValueError):
                identity.inspect_identity(self.remote)
        with patch.object(self.remote, "open", return_value=io.BytesIO(b"short")) as opened:
            opened.return_value.stat = lambda: self.remote.lstat(self.paths[0])
            with self.assertRaises(ValueError):
                identity.inspect_identity(self.remote)
