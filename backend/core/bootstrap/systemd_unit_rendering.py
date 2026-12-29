"""SoAI - Render the shared systemd unit template [backend/core/bootstrap/systemd_unit_rendering.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from string import Template

from core.filesystem.open_files import open_text

__all__ = ("render_systemd_unit",)


def render_systemd_unit(
    working_directory: str, *, launcher_relative_path: str, managed_marker: str
) -> str:
    template_path = os.path.join(os.path.dirname(__file__), "launcher_posix", "soai.service.in")
    with open_text(template_path, encoding="utf-8") as handle:
        template = Template(handle.read())
    return template.substitute(
        managed_header=(
            f"# soai.service\n# {managed_marker}. Manual edits may be overwritten.\n"
            if managed_marker
            else ""
        ),
        working_directory=working_directory,
        launcher_path=f"{working_directory}/{launcher_relative_path}",
    )
