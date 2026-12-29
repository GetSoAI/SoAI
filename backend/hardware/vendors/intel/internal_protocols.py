"""SoAI - Intel native context acquisition contracts [backend/hardware/vendors/intel/internal_protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

__all__ = ("IgclNativeContextOpenerProtocol",)


class IgclNativeContextOpenerProtocol[T](Protocol):
    def __call__(self, pci_bdf: str) -> AbstractContextManager[T]: ...
