"""SoAI - Automatic update security hardening findings [backend/core/security/update_hardening.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.config.protocols import ConfigProtocol
from core.security.hardening_types import SecurityHardeningIssue

__all__ = ("collect_update_hardening_issues",)


def collect_update_hardening_issues(
    config: ConfigProtocol,
) -> tuple[SecurityHardeningIssue, ...]:
    if config.get_bool("SYSTEM.RUNTIME.STAY_OFFLINE"):
        return ()
    issues: list[SecurityHardeningIssue] = []
    if not config.get_bool("SYSTEM.UPDATER.AUTO_CHECK"):
        issues.append(
            SecurityHardeningIssue(
                issue_id="soai_update_check_disabled",
                message=(
                    "Automatic checks for SoAI updates are off, so security fixes can go "
                    "unnoticed. Turn them on, or check for updates regularly yourself. "
                    "SoAI never installs its own updates without confirmation."
                ),
                config_keys=("SYSTEM.UPDATER.AUTO_CHECK",),
            )
        )
    if not config.get_bool("PLUGINS.BACKEND_UPDATES.AUTO_UPDATE_BUILTIN"):
        issues.append(
            SecurityHardeningIssue(
                issue_id="builtin_backend_auto_update_disabled",
                message=(
                    "Automatic updates for built-in backends are off, so backends can stay on "
                    "versions with known vulnerabilities. Turn them on, or update backends "
                    "yourself."
                ),
                config_keys=("PLUGINS.BACKEND_UPDATES.AUTO_UPDATE_BUILTIN",),
            )
        )
    return tuple(issues)
