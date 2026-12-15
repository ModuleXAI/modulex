"""Guard against unreviewed captures and unexpected files, including under innocuous extensions."""
import re
import unittest
from pathlib import Path

from source_review import review
from static_assets import BINARY_HASHES, PUBLIC, check_svg


class StaticAssets(unittest.TestCase):
    def test_public_assets(self):
        root = Path(__file__).resolve().parents[1] / "web/public"
        self.assertFalse(list(review({"web/public/" + key: (root / key).read_bytes() for key in PUBLIC})))

    def test_readme_media_is_reviewed_per_file(self):
        root = Path(__file__).resolve().parents[1]
        readme = (root / "README.md").read_text(encoding="utf-8")
        # Include <picture> sources as well as Markdown images and download links.
        self.assertEqual(
            set(re.findall(r"docs/media/[\w.-]+", readme)),
            {name for name in BINARY_HASHES if name.startswith("docs/media/")},
        )
        for name in BINARY_HASHES:
            if name.startswith("docs/media/"):
                with self.subTest(name=name):
                    data = (root / name).read_bytes()
                    self.assertFalse(list(review({name: data})))
                    self.assertTrue(list(review({name: data + b"unreviewed"})))
                    self.assertTrue(list(review({"docs/media/copy" + Path(name).suffix: data})))

    def test_private_content_rejected(self):
        for child in ('<image href="data:image/png;base64,AA=="/>', '<metadata>personal</metadata>',
                      '<g onload="x"/>', '<text>personal</text>', '<script/>', '<!-- personal -->',
                      '<rect fill="url(https://example.org/pixel)"/>', '<foreignObject/>'):
            with self.subTest(child=child), self.assertRaises(ValueError):
                check_svg(f'<svg xmlns="http://www.w3.org/2000/svg">{child}</svg>'.encode())
        for name, body in {
            "web/public/onboarding/welcome-light.png": b"unreviewed",
            "web/lib/icons/modulex.json": b"{}",
            "web/public/extra.svg": b"<svg/>",
            "docs/media/extra.mp4": b"unreviewed",
            "web/app/favicon.ico": b"unreviewed",
            "web/lib/icons/extra.json": b"{}",
            "web/lib/demo.ts": b"data:image/png;base64," + b"A" * 128,
            "web/lib/ui.txt": b"\0pixels",
            "web/public/light.svg": b"<svg>",
        }.items():
            self.assertTrue(list(review({name: body})), name)


if __name__ == "__main__":
    unittest.main()
