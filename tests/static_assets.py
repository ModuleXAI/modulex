"""Small allowlist for original static graphics shared by source and Docker checks."""
from __future__ import annotations

import hashlib
import re
from xml.etree import ElementTree

THEMES = {"light.svg", "dark.svg", "midnight.svg"}
PUBLIC = THEMES | {
    "modulex-logo.svg", "modulex-logo-light.svg", "modulex-text-logo.svg",
    "modulex-text-logo-light.svg", "images/placeholder-image.png",
    "onboarding/welcome-dark.png", "onboarding/welcome-light.png",
}
ICON_HASHES = {
    "web/lib/icons/known-providers.json": "03a56f8b2178e5ceaf3455d9716b7e13fe2617158f33ff9d6fd37befdd14c41c",
    "web/lib/icons/logos.json": "278052eb6e6cb1cb5986f483398ed89881aad6a10fa40cbb93824b9dc0f10822",
    "web/lib/icons/modulex.json": "026962567b9337ad65857c054e2646987f25ab8c20e09f4a96516e7ba2a5d6f7",
}
BINARY_HASHES = {
    "docs/media/canvas.gif": "df5a563a16878fc76c00461eed7ed972c4324ffb0ab9c042f0cb17cad4daf026",
    "docs/media/chat-to-canvas.mp4": "35a49d1a75f0ba911b2ec35482591de61a83160f0430fe6acdb3baba0d464ed9",
    "docs/media/chat.gif": "9db2171722123c777d5f5c93c9aa936979f9bbbc441c8a3ddb45b544a3556b50",
    "docs/media/feedback-triage.webp": "46ace23e4659a2296fd670268da247b5cfc3fea3ad6d2de312c2f93f467cb98b",
    "docs/media/local-cli.gif": "35099993a534df42d59f35c1da5845eec1316517cbe3129f5d8e19100e5fc068",
    "docs/media/local-cli.webp": "a2801bb731cc8b5edd20fca796127ddde6c3e3c8f63c0f459e5e19a3383b339f",
    "docs/media/mobile-release.webp": "3460b83ccc0ef8e2d8626241bd53d1fdf5e7dce160ffbb5354ba9335f691c99a",
    "docs/media/railway-deploy.gif": "44e737559f6f1d4707fc21dff69a86154edb5c2353b3cb142e8a853f57724b89",
    "docs/media/railway.gif": "1b6e0af313830383693e79fb569c82f46b08a5dd03f07466decd59b0252c7f86",
    "docs/media/railway.webp": "95e7272ea82c5b0c7ab0875bd11b5e7f313b9607a41fa3770e4e98ea35553fa6",
    "docs/media/release-chat.webp": "eb4c8ffb45a3f90c97467a0da5a2c674646a9c5c899872c5c1e42f64682fda35",
    "docs/media/workflow.gif": "43ee9c40f0f201ec4b55d830ebba66e38738ec01489ada3bfe104ac1ff0bee30",
    "web/public/images/placeholder-image.png": "d8c1923e20a32ae14f60c97a777df37242359943456eead055be2cc023577f51",
    "web/public/onboarding/welcome-dark.png": "bfb25cc7d24612556eafd010d234ba8ea469b2e82f05c87a785f402d12a272ae",
    "web/public/onboarding/welcome-light.png": "fe0b191b33efcd5f1a18368ab6c88c9fa192dc8c80ba30fa41d01b893614ca90",
    "web/app/favicon.ico": "0864d20be59e101138450bcad0de29f4b13fffbfab9ba5389989f6a3bb6367b5",
}
SVG = "{http://www.w3.org/2000/svg}"
TAGS = {"svg", "rect", "circle", "g", "path", "clipPath", "defs"}
ATTRIBUTES = {
    "viewBox", "x", "y", "width", "height", "cx", "cy", "r", "rx", "d", "id",
    "fill", "fill-rule", "clip-rule", "clip-path", "opacity", "stroke", "stroke-width",
    "stroke-linecap", "stroke-linejoin",
}


def check_svg(data: bytes, *, theme=False):
    # No DTDs, comments, processing instructions, embedded raster data or hidden text.
    if len(data) > (8192 if theme else 131072) or b"<!" in data or b"<?" in data or b"\0" in data:
        raise ValueError("Unreviewed SVG structure")
    try:
        root = ElementTree.fromstring(data.decode("utf-8"))
    except (ElementTree.ParseError, UnicodeError) as error:
        raise ValueError("Invalid SVG") from error
    if root.tag != SVG + "svg" or (theme and root.get("viewBox") != "0 0 460 254"):
        raise ValueError("Invalid SVG viewport")
    for node in root.iter():
        if node.tag not in {SVG + name for name in TAGS} or (node.text or "").strip() or (node.tail or "").strip():
            raise ValueError("Unreviewed SVG content")
        for key, value in node.attrib.items():
            if key == "clip-path" and re.fullmatch(r"url\(#[\w.-]+\)", value):
                continue
            if key not in ATTRIBUTES or not re.fullmatch(r"[-a-zA-Z0-9_#., +]+", value):
                raise ValueError("Unreviewed SVG attribute")


def approved_binary(name: str, data: bytes) -> bool:
    return name in BINARY_HASHES and hashlib.sha256(data).hexdigest() == BINARY_HASHES[name]
