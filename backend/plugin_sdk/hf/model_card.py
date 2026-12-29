"""SoAI - Hugging Face model card descriptions [backend/plugin_sdk/hf/model_card.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import re
from urllib.parse import quote

import httpx2
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from core.errors.exception_logging import log_handled_exception
from core.types.protocols import HttpClientProtocol
from core.web.html_metadata import extract_html_text_excerpt
from plugin_sdk.protocols import LoggerProtocol

__all__ = ("hf_fetch_model_description",)

OPERATION_MODEL_CARD_DESCRIPTION = "plugin_sdk.hf.model_card.description"


def _extract_description(markdown: str) -> str:
    content = re.sub(
        r"\A\ufeff?---\s*\n.*?\n(?:---|\.\.\.)\s*(?:\n|$)",
        "",
        markdown,
        count=1,
        flags=re.DOTALL,
    )
    document = BeautifulSoup(MarkdownIt("commonmark").render(content), "html.parser")
    for paragraph in document.find_all("p"):
        summary = extract_html_text_excerpt(html_text=str(paragraph), max_chars=500)
        for navigation in paragraph.find_all(["a", "script", "style", "code"]):
            navigation.decompose()
        if any(character.isalpha() for character in paragraph.get_text()):
            return summary
    return ""


async def hf_fetch_model_description(
    client: HttpClientProtocol,
    repo_id: str,
    headers: dict[str, str],
    *,
    branch: str,
    timeout: float,
    logger: LoggerProtocol | None,
) -> str:
    url = (
        f"https://huggingface.co/{quote(repo_id, safe='/')}/raw/{quote(branch, safe='')}/README.md"
    )
    try:
        async with asyncio.timeout(min(timeout, 5.0)):
            async with client.stream(
                "GET", url, headers=headers, timeout=min(timeout, 5.0), follow_redirects=True
            ) as response:
                response.raise_for_status()
                content = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    content.extend(chunk[: 65536 - len(content)])
                    if len(content) >= 65536:
                        break
        return _extract_description(content.decode("utf-8", errors="replace"))
    except (httpx2.HTTPError, TimeoutError) as exception:
        if logger:
            log_handled_exception(
                logger,
                exception,
                message="Hugging Face model description unavailable.",
                operation=OPERATION_MODEL_CARD_DESCRIPTION,
                details={"repo_id": repo_id},
                level="debug",
            )
        return ""
