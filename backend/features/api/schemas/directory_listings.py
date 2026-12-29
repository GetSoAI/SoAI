"""SoAI - Directory listing admission request schema [backend/features/api/schemas/directory_listings.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from pydantic import BaseModel, Field

__all__ = ("LISTING_ID_PATTERN", "StartDirectoryListingRequest")

LISTING_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"


class StartDirectoryListingRequest(BaseModel):
    listing_id: str = Field(min_length=1, max_length=128, pattern=LISTING_ID_PATTERN)
    path: str = Field(min_length=1)
