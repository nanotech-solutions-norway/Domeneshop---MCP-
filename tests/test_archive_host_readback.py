"""Synthetic offline tests, never open a real connection."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts")] + sys.path):
    import pip_archive_compare as app
    try:
        from .test_pip_host_readback import Remote
    except ImportError:
        from test_pip_host_readback import Remote


class Archive(unittest.TestCase):
    def setUp(self):
        self.remote = Remote()
        root = app.PIP + "/"
        self.paths = [root + x for x in ("health.php", "fixture.php", "config/.htaccess",
                                         "config/index.php")]
        self.remote.files.update(dict.fromkeys(self.paths, b"synthetic-canary"))
        self.data = b"x" * 280
        self.remote.files[self.paths[-1]] = self.data
        self.remote.files[root + "config/pip_config.local.php"] = b"forbidden"
        self.enterContext(patch.dict(app.REFERENCES, index2=app.tag("index2", self.data)))
        self.https = self.enterContext(patch.object(app.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value

    def test_no_body_or_redirect(self):
        response = self.conn.getresponse.return_value
        response.status = 302
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(app.inspect_archive(self.remote))
        self.assertEqual(self.remote.opened, self.paths)
        self.https.assert_called_once_with("www.atlas-ai.no", timeout=10)
        self.conn.request.assert_called_once_with("HEAD", "/atlas_pip2/config/index.php")
        response.read.assert_not_called()
        self.assertIn("unexpected_status", log.getvalue())
        for value in ["synthetic-canary", "forbidden", app.PIP, *app.REFERENCES.values()]:
            self.assertNotIn(value, log.getvalue())

    def test_only_index_denial(self):
        self.conn.getresponse.return_value.status = 403
        self.assertEqual(app.check_index(self.remote), "denied_403")
        self.conn.request.side_effect = TimeoutError()
        self.assertEqual(app.check_index(self.remote), "transport_unverified")

    def test_unverified_target_never_probed(self):
        path = self.paths[-1]
        for data in [b"y" * 280, b"short", self.data + b"x"]:
            self.remote.files[path] = data
            self.assertEqual(app.check_index(self.remote), "not_probed")
        self.remote.files[path] = self.data
        self.remote.links.add(path)
        self.assertEqual(app.check_index(self.remote), "not_probed")
        self.remote.links.clear()
        del self.remote.files[path]
        self.assertEqual(app.check_index(self.remote), "not_probed")
        self.https.assert_not_called()

    def test_archive_match(self):
        data = b"a\nb\n"
        with patch.dict(app.REFERENCES, fixture2=app.tag("fixture2", data)):
            self.assertEqual(app.compare("fixture2", data), "exact")
            self.assertEqual(app.compare("fixture2", b"a\r\nb\r\n"), "eol_only")
            self.assertEqual(app.compare("fixture2", b"a\nb\r\n"), "different")
            self.assertEqual(app.compare("fixture4", data), "different")
