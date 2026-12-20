import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from site_audit import audit

HERE = Path(__file__).resolve().parent
ORIGIN = "https://example.org"


class SiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "site"
        shutil.copytree(HERE / "example", self.root)
        self.html = self.root / "index.html"
        self.xml = self.root / "sitemap.xml"

    def change(self, old, new, path=None):
        path = path or self.html
        source = path.read_text()
        self.assertIn(old, source)
        path.write_text(source.replace(old, new))

    def errors(self, prefix="/"):
        return "\n".join(audit(self.root, ORIGIN, prefix)["errors"])

    def test_clean(self):
        self.assertEqual(audit(self.root, ORIGIN), dict(pages=1, cards=1, errors=[]))

    def test_cli(self):
        cmd = [sys.executable, str(HERE / "site_audit.py"), str(self.root), "--origin", ORIGIN, "--json"]
        clean = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(clean.returncode, 0)
        self.change("#preview", "#removed")
        broken = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(broken.returncode, 1)
        self.assertIn("missing anchor", json.loads(broken.stdout)["errors"][0])

    def test_cross_page(self):
        (self.root / "notes").mkdir()
        notes = self.root / "notes/index.html"
        notes.write_text(self.html.read_text().replace(ORIGIN + '/"', ORIGIN + '/notes/"')
                         .replace('src="site-audit.png"', 'src="../site-audit.png"'))
        self.change('</urlset>', '<url><loc>https://example.org/notes/</loc></url></urlset>', self.xml)
        self.change('#preview', 'notes/?v=3#%70review')
        self.assertEqual(self.errors(), "")
        self.change('id="preview"', 'id="gone"', notes)
        self.assertIn("missing anchor /notes/#preview", self.errors())

    def test_external_links_are_offline(self):
        self.change("</body>", '<a href="//other.example/absent">More</a></body>')
        with patch("socket.socket", side_effect=AssertionError):
            self.assertEqual(self.errors(), "")

    def test_structure(self):
        self.change('<h2 id="preview">', '<h4 id="preview"><span id="preview"></span>')
        self.change(' alt="Site Audit preview"', '')
        errors = self.errors()
        for issue in ("missing image alt", "heading jump", "duplicate or empty id"):
            self.assertIn(issue, errors)

    def test_metadata(self):
        self.change('content="1200"', 'content="1"')
        self.change('name="twitter:image:alt"', 'name="unused"')
        self.change('rel="canonical"', 'rel="alternate"')
        for issue in ("1200x630", "nonempty twitter:image:alt", "canonical should be"):
            self.assertIn(issue, self.errors())

    def test_unreadable_card(self):
        (self.root / "site-audit.png").write_bytes(b"not a PNG")
        self.assertIn("unreadable og:image", self.errors())

    def test_symlink_outside_build(self):
        link = self.root / "outside.png"
        link.symlink_to(self.xml.parent.parent / "file")
        link.resolve().write_text("external")
        self.change('src="site-audit.png"', 'src="outside.png"')
        self.assertIn("missing target /outside.png", self.errors())

    def test_sitemap(self):
        self.change("</urlset>", "<url><loc>https://example.org/</loc></url><url/></urlset>", self.xml)
        self.assertIn("sitemap duplicate", self.errors())
        self.assertIn("exactly one loc", self.errors())
        self.xml.write_text("<urlset>")
        self.assertIn("invalid sitemap", self.errors())
        self.xml.unlink()
        self.assertIn("missing sitemap", self.errors())

    def test_prefix(self):
        self.change("https://example.org/", "https://example.org/old/", self.xml)
        self.assertIn("sitemap unexpected URL", self.errors())
        self.assertIn("sitemap missing", self.errors())
        self.assertIn("no HTML pages matched", self.errors("/absent/"))

    def test_config(self):
        for invalid in ["file:///tmp", "example.org", ORIGIN + "/page", ORIGIN + ":bad"]:
            with self.assertRaises(ValueError):
                audit(self.root, invalid)
