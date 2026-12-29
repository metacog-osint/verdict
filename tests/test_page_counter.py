"""The page view counter: one on every page, and a Content-Security-Policy that lets it load and report.
"spa" is false: with it on, each move to another #section of a page counts as another page view."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "https://static.cloudflareinsights.com"
REPORT = "https://cloudflareinsights.com"
TAG = re.compile(r'<script type="module" src="https://static\.cloudflareinsights\.com/beacon\.min\.js" '
                 r"data-cf-beacon='\{\"token\": \"[0-9a-f]{32}\", \"spa\": false\}'></script>\s*</body>")


def pages() -> dict[str, str]:
    return {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
            for folder in ("site", "site_src") for p in (ROOT / folder).rglob("*.html")}


def policies() -> dict[str, str]:
    found = {}
    for name, html in pages().items():
        found[name] = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html).group(1)
    return found


class PageCounter(unittest.TestCase):
    def test_every_page_carries_one_counter(self):
        found = pages()
        self.assertIn("site/index.html", found)
        self.assertIn("site_src/404.html", found)
        for name, html in found.items():
            with self.subTest(page=name):
                self.assertEqual(html.count("cloudflareinsights.com/beacon"), 1)
                self.assertRegex(html, TAG)

    def test_the_policy_allows_the_counter_and_no_other_outside_script(self):
        for name, text in policies().items():
            with self.subTest(policy=name):
                scripts = re.search(r"script-src ([^;]*);", text).group(1).split()
                self.assertEqual([s for s in scripts if s.startswith("http")], [SCRIPT])
                self.assertIn(REPORT, re.search(r"connect-src ([^;]*);", text).group(1).split())


if __name__ == "__main__":
    unittest.main()
