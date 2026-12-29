#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
set -euo pipefail

soai_launcher__scan_initial_user() {
    SOAI_INITIAL_USER_ACTION="none"
    local token option expects_value=0 candidate=0 help_requested=0 version_requested=0
    for token in "$@"; do
        if [ "$expects_value" = "1" ]; then
            expects_value=0
            case "$token" in -*) ;; *) continue ;; esac
        fi
        [ "$token" != "--" ] || break
        case "$token" in
            help|--help|-h) help_requested=1 ;;
            version|--version|-version) version_requested=1 ;;
        esac
        option="${token%%=*}"
        case "$option" in
            provision-initial-user|password-stdin|--provision-initial-user*|--password-stdin*) candidate=1 ;;
            --?*)
                case "--provision-initial-user" in "$option"*) candidate=1 ;; esac
                case "--password-stdin" in "$option"*) candidate=1 ;; esac
                ;;
        esac
        case "$token" in
            reset-user-password|--reset-user-password|-reset-user-password|provision-initial-user|--provision-initial-user) expects_value=1 ;;
        esac
    done
    [ "$candidate" = "1" ] || return 0
    if [ "$help_requested" = "1" ]; then SOAI_INITIAL_USER_ACTION="help"; return 0; fi
    if [ "$version_requested" = "1" ]; then SOAI_INITIAL_USER_ACTION="version"; return 0; fi
    SOAI_INITIAL_USER_ACTION="invalid"
    local username_seen=0 stdin_seen=0
    while [ "$#" -gt 0 ]; do
        token="$1"
        shift
        case "$token" in
            --provision-initial-user=*|provision-initial-user=*)
                [ "$username_seen" = "0" ] && [ -n "${token#*=}" ] || return 0
                username_seen=1
                ;;
            --provision-initial-user|provision-initial-user)
                [ "$username_seen" = "0" ] && [ "$#" -gt 0 ] && [ -n "$1" ] || return 0
                case "$1" in -*) return 0 ;; esac
                username_seen=1
                shift
                ;;
            --password-stdin|password-stdin)
                [ "$stdin_seen" = "0" ] || return 0
                stdin_seen=1
                ;;
            --verbose|-verbose|verbose) ;;
            *) return 0 ;;
        esac
    done
    if [ "$username_seen" = "1" ]; then SOAI_INITIAL_USER_ACTION="provision"; fi
}

soai_launcher__dispatch_initial_user() {
    soai_launcher__scan_initial_user "$@"
    [ "$SOAI_INITIAL_USER_ACTION" != "none" ] || return 0
    case "$SOAI_INITIAL_USER_ACTION" in
        help|version)
            source "${SCRIPT_DIR}/backend/core/bootstrap/launcher_posix/cli_information.sh"
            if [ "$SOAI_INITIAL_USER_ACTION" = "help" ]; then
                soai_launcher__print_help
                exit 0
            fi
            soai_launcher__print_version
            exit "$?"
            ;;
        invalid)
            echo "Invalid offline provisioning invocation. Use --provision-initial-user USERNAME [--password-stdin] [--verbose] without other actions or operands." >&2
            exit 2
            ;;
    esac
    local runtime_path="${SOAI_VENV_PATH:-${SCRIPT_DIR}/soai_main_venv}"
    case "$runtime_path" in /*) ;; *) runtime_path="${SCRIPT_DIR}/${runtime_path}" ;; esac
    if [ ! -x "${runtime_path}/bin/python" ]; then
        echo "The installed managed Python runtime is missing. Repair the installation before provisioning." >&2
        exit 1
    fi
    export PYTHONPATH="${SCRIPT_DIR}/backend"
    export PYTHONDONTWRITEBYTECODE=1
    exec "${runtime_path}/bin/python" -P -c '
import sys
try:
    from core.bootstrap.launch_console import emit, runtime_import_failure_message
except ImportError as exception:
    sys.stderr.write("Required installed launcher modules are unavailable. Repair the installation before provisioning.\n")
    raise SystemExit(1) from exception
try:
    from app.cli.entrypoint import cli_entrypoint
except ImportError as exception:
    emit("ERROR", runtime_import_failure_message(exception.name))
    raise SystemExit(1) from exception
try:
    result = cli_entrypoint(sys.argv[1:], initial_user_cli_module="app.cli.initial_user_entrypoint")
except TypeError as exception:
    emit("ERROR", "The installed CLI cannot perform offline provisioning. Repair the installation before retrying.")
    raise SystemExit(1) from exception
raise SystemExit(result)
' "$@"
}


soai_launcher__main() {
    SOAI_LAUNCHER_SOURCE_PATH="${BASH_SOURCE[0]}"
    SOAI_LAUNCHER_LINK_DEPTH=0
    while [ -L "$SOAI_LAUNCHER_SOURCE_PATH" ]; do
        SOAI_LAUNCHER_LINK_DEPTH=$((SOAI_LAUNCHER_LINK_DEPTH + 1))
        if [ "$SOAI_LAUNCHER_LINK_DEPTH" -gt 40 ]; then
            echo "ERROR: SoAI launcher symbolic-link depth exceeds 40." >&2
            exit 1
        fi
        SOAI_LAUNCHER_SOURCE_DIRECTORY="$(cd -P "$(dirname "$SOAI_LAUNCHER_SOURCE_PATH")" && pwd)"
        SOAI_LAUNCHER_LINK_TARGET="$(readlink "$SOAI_LAUNCHER_SOURCE_PATH")"
        case "$SOAI_LAUNCHER_LINK_TARGET" in
            /*) SOAI_LAUNCHER_SOURCE_PATH="$SOAI_LAUNCHER_LINK_TARGET" ;;
            *) SOAI_LAUNCHER_SOURCE_PATH="${SOAI_LAUNCHER_SOURCE_DIRECTORY}/${SOAI_LAUNCHER_LINK_TARGET}" ;;
        esac
    done
    SOAI_EXPLICIT_ROOT="$(cd -P "$(dirname "$SOAI_LAUNCHER_SOURCE_PATH")" && pwd)"
    cd "$SOAI_EXPLICIT_ROOT"
    SCRIPT_DIR="$SOAI_EXPLICIT_ROOT"
    SOAI_EXPLICIT_LAUNCHER_RELATIVE_PATH="soai.sh"
    soai_launcher__dispatch_initial_user "$@"
    source "${SCRIPT_DIR}/backend/core/bootstrap/launcher_posix/update_recovery.sh"
    soai_launcher__recover_update_transactions "$@" || exit 1
    SOAI_EXPLICIT_ENTRYPOINT="${SOAI_EXPLICIT_ROOT}/backend/main.py"
    SOAI_EXPLICIT_PYTHONPATH="${SOAI_EXPLICIT_ROOT}/backend"
    SOAI_EXPLICIT_EDITION="soai-core"
    SOAI_EXPLICIT_POST_UPDATE_HOOK_MODULE="app.updater.post_update_hook"
    SOAI_EXPLICIT_PRODUCT_VERSION="$(<"${SOAI_EXPLICIT_ROOT}/VERSION")"
    SOAI_EXPLICIT_CORE_VERSION="$SOAI_EXPLICIT_PRODUCT_VERSION"
    SOAI_EXPLICIT_ENTRYPOINT_RELATIVE_PATH="backend/main.py"
    SOAI_EXPLICIT_EDITION_ROOT_ENTRIES=""
    SOAI_EXPLICIT_SYSTEMD_MANAGED_MARKER=""
    source "${SOAI_EXPLICIT_ROOT}/backend/core/bootstrap/launcher_posix/driver.sh"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    soai_launcher__main "$@"
fi
