#!/usr/bin/env bash
# SoAI - POSIX launcher console logging primitives [backend/core/bootstrap/launcher_posix/logging.sh]
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

SOAI_LAUNCHER_COLOR_RESET=$'\033[0m'
SOAI_LAUNCHER_COLOR_INFO=$'\033[92m'
SOAI_LAUNCHER_COLOR_WARNING=$'\033[93m'
SOAI_LAUNCHER_COLOR_ERROR=$'\033[91m'
SOAI_LAUNCHER_COLOR_TAG=$'\033[38;5;215m'
SOAI_LAUNCHER_COLOR_SEP=$'\033[38;5;246m'

soai_launcher__log() {
    local level="$1"
    local color="$2"
    local message="$3"
    printf '%s%s%s %s-%s %s[SoAI/Launcher]%s %s-%s %s%s%s %s-%s %s\n' \
        "$SOAI_LAUNCHER_COLOR_SEP" \
        "$(date -u '+%Y-%m-%d %H:%M:%S UTC')" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$SOAI_LAUNCHER_COLOR_SEP" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$SOAI_LAUNCHER_COLOR_TAG" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$SOAI_LAUNCHER_COLOR_SEP" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$color" \
        "$level" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$SOAI_LAUNCHER_COLOR_SEP" \
        "$SOAI_LAUNCHER_COLOR_RESET" \
        "$message"
}

soai_managed_runtime__die() {
    if [ "${SOAI_INSTALL_UI_ENABLED:-0}" = 1 ]; then
        soai_install_ui__failure "$1"
        return 1
    fi
    soai_launcher__log ERROR "$SOAI_LAUNCHER_COLOR_ERROR" "$1" >&2
    return 1
}

soai_launcher__info() {
    if [ "${SOAI_INSTALL_UI_ENABLED:-0}" = 1 ]; then
        soai_install_ui__record INFO "$1"
        return
    fi
    soai_launcher__log INFO "$SOAI_LAUNCHER_COLOR_INFO" "$1"
}

soai_launcher__warn() {
    if [ "${SOAI_INSTALL_UI_ENABLED:-0}" = 1 ]; then
        soai_install_ui__message warning "$1"
        return
    fi
    soai_launcher__log WARNING "$SOAI_LAUNCHER_COLOR_WARNING" "$1" >&2
}
