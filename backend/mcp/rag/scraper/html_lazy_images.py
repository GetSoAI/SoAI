"""SoAI - Web scraper lazy image resolution [backend/mcp/rag/scraper/html_lazy_images.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

__all__ = ("resolve_lazy_images",)

_LAZY_SRC_ATTRS: tuple[str, ...] = (
    "data-src",
    "data-lazy-src",
    "data-original",
    "data-lazy",
    "data-url",
)

_PLACEHOLDER_INDICATORS: tuple[str, ...] = (
    "data:image/",
    "blank.",
    "placeholder",
    "spacer",
    "pixel",
    "loading.",
    "spinner",
)


def _src_is_placeholder(src_value: str) -> bool:
    if not src_value:
        return True
    lowered = src_value.lower().strip()
    if not lowered:
        return True
    return any(indicator in lowered for indicator in _PLACEHOLDER_INDICATORS)


def resolve_lazy_images(root: Tag | BeautifulSoup) -> None:
    for img in root.find_all("img"):
        current_src = img.get("src")
        current_src_str = str(current_src).strip() if current_src else ""
        if not _src_is_placeholder(current_src_str):
            continue
        for attr in _LAZY_SRC_ATTRS:
            lazy_value = img.get(attr)
            if isinstance(lazy_value, str) and lazy_value.strip():
                img["src"] = lazy_value.strip()
                break
        lazy_srcset = img.get("data-srcset")
        if not isinstance(lazy_srcset, str) or not lazy_srcset.strip():
            continue
        existing_srcset = img.get("srcset")
        if not existing_srcset or not str(existing_srcset).strip():
            img["srcset"] = lazy_srcset.strip()
