"""SoAI - Private attachment file identities [backend/core/people_chat/content.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import re

from core.files.content_errors import FileContentChangedError
from core.files.file_identity import FileIdentity
from core.files.managed_file_opening import open_managed_file_descriptor


def attachment_path(root: str, key: str) -> str:
    if re.fullmatch("[0-9a-f]{32}", key) is None:
        raise FileContentChangedError("Invalid attachment key.")
    return os.path.join(root, key)


def private_identity(descriptor: int) -> FileIdentity:
    metadata = os.fstat(descriptor)
    if metadata.st_nlink != 1:
        raise FileContentChangedError("Attachment has unexpected links.")
    return FileIdentity.from_stat(metadata)


def open_private_attachment(root: str, key: str) -> tuple[int, FileIdentity]:
    opened = open_managed_file_descriptor(root, attachment_path(root, key))
    transferred = False
    try:
        identity = private_identity(opened.descriptor)
        transferred = True
        return opened.descriptor, identity
    finally:
        if not transferred:
            os.close(opened.descriptor)


__all__ = ("attachment_path", "private_identity", "open_private_attachment")
