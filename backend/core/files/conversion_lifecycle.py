"""SoAI - Durable file conversion staging states [backend/core/files/conversion_lifecycle.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.files.commit_receipt import FileCleanupIncompleteError, FilePublicationUncertainError

__all__ = (
    "CONVERSION_PUBLICATION_STARTED",
    "CONVERSION_RECOVERY_CODES",
    "CONVERSION_STAGING_RETIRABLE",
    "CONVERSION_STAGING_RETIRED",
)

CONVERSION_PUBLICATION_STARTED = "conversion_publication_started"
CONVERSION_STAGING_RETIRABLE = "conversion_staging_retirable"
CONVERSION_STAGING_RETIRED = "conversion_staging_retired"
CONVERSION_RECOVERY_CODES = (FileCleanupIncompleteError.code, FilePublicationUncertainError.code)
