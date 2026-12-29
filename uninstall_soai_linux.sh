#!/usr/bin/env bash
# SoAI - Linux installation removal [uninstall_soai_linux.sh]
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
set -euo pipefail

SOAI_UNINSTALL_SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/$(basename "${BASH_SOURCE[0]}")"
SOAI_UNINSTALL_ROOT="$(dirname "$SOAI_UNINSTALL_SCRIPT_PATH")"
SOAI_UNINSTALL_UNIT_PATH="/etc/systemd/system/soai.service"
SOAI_UNINSTALL_COMMAND_PATH="/usr/local/bin/soai"
SOAI_UNINSTALL_BLOCKED_ROOTS="/ /boot /etc /home /opt /root /srv /usr /var"
SOAI_UNINSTALL_EDITION=""
SOAI_UNINSTALL_ASSUME_YES=0
SOAI_UNINSTALL_KEEP_DATA=0
SOAI_UNINSTALL_DRY_RUN=0
SOAI_UNINSTALL_REMOVE_UNIT=0
SOAI_UNINSTALL_REMOVE_COMMAND=0
SOAI_UNINSTALL_PURGE_LOCK=""
SOAI_UNINSTALL_TARGETS=()

soai_uninstall__status() {
    printf ">>> %s\n" "$*" >&2
}

soai_uninstall__die() {
    printf "ERROR: %s\n" "$*" >&2
    exit 1
}

soai_uninstall__managed_root_entries() {
    printf "%s\n" CHANGE-DATES.md COMMERCIAL-LICENSE.md COMMERCIAL-LICENSING-AVAILABILITY.md COMMERCIAL-SUPPORT-TERMS.md ORGANIZATION-EVALUATION-TERMS.md install-soai-from-release.bat install-soai-from-release.command install-soai-from-release.sh install-soai-linux.sh install-soai-macos.command install-soai-windows.ps1 uninstall-soai-linux.sh
    printf "%s\n" \
        backend frontend plugins licenses docs \
        VERSION release-info-v1.json CHANGE_DATES.md COMMERCIAL_LICENSING_AVAILABILITY.md COMMERCIAL_LICENSE.md \
        COMMERCIAL_SUPPORT_TERMS.md LICENSE.md README.md NOTICE LICENSING.md \
        PRIVACY.md ORGANIZATION_EVALUATION_TERMS.md DOCUMENTATION.md SECURITY.md \
        RELEASE_NOTES.md requirements.txt install_soai_macos.command install_soai_windows.ps1 install_soai_linux.sh \
        soai.sh soai.command soai.exe soai.exe.config soai-app.ico \
        Microsoft.Web.WebView2.Core.dll Microsoft.Web.WebView2.WinForms.dll WebView2Loader.dll \
        msvcp140.dll msvcp140_1.dll msvcp140_2.dll msvcp140_atomic_wait.dll msvcp140_codecvt_ids.dll \
        vcruntime140.dll vcruntime140_1.dll python runtime-assets installer-support \
        install_soai_from_release.sh install_soai_from_release.command \
        install_soai_from_release.bat uninstall_soai_linux.sh
    if [ "$SOAI_UNINSTALL_EDITION" = "soai-os" ]; then
        printf "%s\n" soai_os
    fi
}

soai_uninstall__runtime_root_entries() {
    printf "%s\n" soai_main_venv __pycache__ restart_purge.log \
        restart_purge.manifest.json restart_purge.sentinel \
        .soai_install_manifest.json .soai_install_in_progress
    if [ "$SOAI_UNINSTALL_KEEP_DATA" = "0" ]; then
        printf "%s\n" data
    fi
}

soai_uninstall__require_supported_platform() {
    if [ "$(uname -s 2>/dev/null || true)" != "Linux" ]; then
        soai_uninstall__die "This uninstaller supports Linux only."
    fi
}

soai_uninstall__require_removable_root() {
    if [ ! -d "$SOAI_UNINSTALL_ROOT" ]; then
        soai_uninstall__die "Installation directory does not exist: ${SOAI_UNINSTALL_ROOT}"
    fi
    case " $SOAI_UNINSTALL_BLOCKED_ROOTS " in
        *" $SOAI_UNINSTALL_ROOT "*)
            soai_uninstall__die "Refusing to uninstall from a system directory: ${SOAI_UNINSTALL_ROOT}"
            ;;
    esac
    if [ -n "${HOME:-}" ] && [ "$SOAI_UNINSTALL_ROOT" = "$HOME" ]; then
        soai_uninstall__die "Refusing to uninstall from the home directory: ${SOAI_UNINSTALL_ROOT}"
    fi
    if [ -e "${SOAI_UNINSTALL_ROOT}/.git" ]; then
        soai_uninstall__die "Refusing to uninstall a Git working tree: ${SOAI_UNINSTALL_ROOT}"
    fi
}

soai_uninstall__require_soai_root() {
    local manifest="${SOAI_UNINSTALL_ROOT}/.soai_install_manifest.json"
    if [ -f "$manifest" ] && [ ! -L "$manifest" ]; then
        if ! grep -q '"product"[[:space:]]*:[[:space:]]*"SoAI"' "$manifest"; then
            soai_uninstall__die "Install manifest does not describe a SoAI installation: ${manifest}"
        fi
        return 0
    fi
    if [ -f "${SOAI_UNINSTALL_ROOT}/.soai_install_in_progress" ]; then
        return 0
    fi
    if [ -f "${SOAI_UNINSTALL_ROOT}/soai.sh" ] && [ -f "${SOAI_UNINSTALL_ROOT}/backend/main.py" ]; then
        return 0
    fi
    soai_uninstall__die "No SoAI installation was found in ${SOAI_UNINSTALL_ROOT}."
}

soai_uninstall__resolve_edition() {
    local manifest="${SOAI_UNINSTALL_ROOT}/.soai_install_manifest.json"
    local edition=""
    if [ -f "$manifest" ]; then
        edition="$(sed -n 's/.*"edition"[[:space:]]*:[[:space:]]*"\([a-z-]*\)".*/\1/p' "$manifest" | head -n 1)"
    fi
    if [ -z "$edition" ] && [ -f "${SOAI_UNINSTALL_ROOT}/soai_os/soai_os.sh" ]; then
        edition="soai-os"
    fi
    if [ "$edition" != "soai-os" ]; then
        edition="soai-core"
    fi
    SOAI_UNINSTALL_EDITION="$edition"
}

soai_uninstall__root_owns_live_process() {
    local proc_entry=""
    local exe_target=""
    for proc_entry in /proc/[0-9]*; do
        exe_target="$(readlink "${proc_entry}/exe" 2>/dev/null || true)"
        if [ -z "$exe_target" ]; then
            continue
        fi
        case "$exe_target" in
            "${SOAI_UNINSTALL_ROOT}"/*) return 0 ;;
        esac
    done
    return 1
}

soai_uninstall__instance_is_running() {
    if soai_uninstall__root_owns_live_process; then
        return 0
    fi
    local lock_pid="${SOAI_UNINSTALL_ROOT}/data/state/locks/soai.runtime.lock.d/pid"
    local record="${SOAI_UNINSTALL_ROOT}/data/temp/soai.pid"
    local owner_pid=""
    if [ -d "${lock_pid%/pid}" ]; then
        if [ ! -f "$lock_pid" ]; then
            return 0
        fi
        owner_pid="$(cat "$lock_pid" 2>/dev/null || true)"
        if [ -n "$owner_pid" ] && kill -0 "$owner_pid" >/dev/null 2>&1; then
            return 0
        fi
    fi
    if [ ! -f "$record" ]; then
        return 1
    fi
    owner_pid="$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9]\{1,\}\).*/\1/p' "$record" | head -n 1)"
    [ -n "$owner_pid" ] && kill -0 "$owner_pid" >/dev/null 2>&1
}

soai_uninstall__unit_belongs_to_root() {
    if [ ! -f "$SOAI_UNINSTALL_UNIT_PATH" ]; then
        return 1
    fi
    grep -Fxq "WorkingDirectory=${SOAI_UNINSTALL_ROOT}" "$SOAI_UNINSTALL_UNIT_PATH" || \
        grep -Fq "ExecStart=${SOAI_UNINSTALL_ROOT}/" "$SOAI_UNINSTALL_UNIT_PATH"
}

soai_uninstall__command_belongs_to_root() {
    [ -L "$SOAI_UNINSTALL_COMMAND_PATH" ] \
        && [ "$(readlink "$SOAI_UNINSTALL_COMMAND_PATH")" = "${SOAI_UNINSTALL_ROOT}/soai.sh" ]
}

soai_uninstall__collect_targets() {
    local entry=""
    local path=""
    path="${SOAI_UNINSTALL_ROOT}/restart_purge.sentinel.worker.lock"
    if [ ! -L "$path" ] && [ -f "$path" ] && [ ! -s "$path" ]; then
        SOAI_UNINSTALL_PURGE_LOCK="$path"
        SOAI_UNINSTALL_TARGETS+=("$path")
    fi
    while IFS= read -r entry; do
        if [ "$SOAI_UNINSTALL_KEEP_DATA" = "1" ]; then
            case "$entry" in
                VERSION|.soai_install_manifest.json|plugins) continue ;;
            esac
        fi
        path="${SOAI_UNINSTALL_ROOT}/${entry}"
        if [ -e "$path" ] || [ -L "$path" ]; then
            SOAI_UNINSTALL_TARGETS+=("$path")
        fi
    done < <(soai_uninstall__managed_root_entries; soai_uninstall__runtime_root_entries)
    for entry in ".soai_install_staging." ".soai_install_previous." ".soai_update_transaction_"; do
        for path in "${SOAI_UNINSTALL_ROOT}/${entry}"*; do
            if [ -e "$path" ] || [ -L "$path" ]; then
                SOAI_UNINSTALL_TARGETS+=("$path")
            fi
        done
    done
}

soai_uninstall__print_help() {
    cat <<'USAGE'
usage: uninstall_soai_linux.sh [OPTIONS]

Remove the SoAI installation that contains this script from the local Linux system.
Application files, the managed runtime, and the systemd service of this installation
are removed. Files SoAI did not install, data directories configured outside the
installation directory, and shared system packages are kept.

options:
  -h, --help       Print this help message and exit.
  -y, --yes        Remove without asking for interactive confirmation.
      --keep-data  Keep user data, installed plugins, and plugin settings.
      --dry-run    Print what would be removed and exit without changing anything.
USAGE
}

soai_uninstall__parse_arguments() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            -h|--help|help) soai_uninstall__print_help; exit 0 ;;
            -y|--yes) SOAI_UNINSTALL_ASSUME_YES=1 ;;
            --keep-data) SOAI_UNINSTALL_KEEP_DATA=1 ;;
            --dry-run) SOAI_UNINSTALL_DRY_RUN=1 ;;
            *) soai_uninstall__die "Unknown option: $1. Run uninstall_soai_linux.sh --help for usage." ;;
        esac
        shift
    done
}

soai_uninstall__print_plan() {
    local path=""
    soai_uninstall__status "SoAI installation: ${SOAI_UNINSTALL_ROOT} (${SOAI_UNINSTALL_EDITION})"
    if [ "${#SOAI_UNINSTALL_TARGETS[@]}" -eq 0 ]; then
        soai_uninstall__status "Nothing to remove."
    else
        soai_uninstall__status "The following paths will be removed:"
        for path in "${SOAI_UNINSTALL_TARGETS[@]}"; do
            printf "  - %s\n" "$path" >&2
        done
    fi
    if [ "$SOAI_UNINSTALL_REMOVE_UNIT" = "1" ]; then
        soai_uninstall__status "The systemd service of this installation is removed: ${SOAI_UNINSTALL_UNIT_PATH}"
    elif [ -f "$SOAI_UNINSTALL_UNIT_PATH" ]; then
        soai_uninstall__status "Keeping ${SOAI_UNINSTALL_UNIT_PATH} because it serves a different installation."
    fi
    if [ "$SOAI_UNINSTALL_REMOVE_COMMAND" = "1" ]; then
        soai_uninstall__status "The command of this installation is removed: ${SOAI_UNINSTALL_COMMAND_PATH}"
    elif [ -e "$SOAI_UNINSTALL_COMMAND_PATH" ] || [ -L "$SOAI_UNINSTALL_COMMAND_PATH" ]; then
        soai_uninstall__status "Keeping ${SOAI_UNINSTALL_COMMAND_PATH} because it belongs to a different installation."
    fi
    soai_uninstall__status "Data directories configured outside ${SOAI_UNINSTALL_ROOT} and shared system packages are kept."
}

soai_uninstall__confirm() {
    local response=""
    if [ "$SOAI_UNINSTALL_ASSUME_YES" = "1" ]; then
        return 0
    fi
    if ! (exec 3<>/dev/tty) 2>/dev/null; then
        soai_uninstall__die "No interactive terminal is available. Re-run with --yes to remove SoAI without confirmation."
    fi
    if ! read -r -p "Remove this SoAI installation? [y/N] " response < /dev/tty; then
        response=""
    fi
    case "$response" in
        y|Y|yes|YES|Yes) return 0 ;;
        *) ;;
    esac
    soai_uninstall__status "Uninstall cancelled."
    exit 1
}

soai_uninstall__elevate_if_required() {
    local needs_root=0
    if [ "${EUID:-$(id -u)}" -eq 0 ]; then
        return 0
    fi
    if [ ! -w "$SOAI_UNINSTALL_ROOT" ] || [ ! -w "$(dirname "$SOAI_UNINSTALL_ROOT")" ]; then
        needs_root=1
    fi
    if [ "$SOAI_UNINSTALL_REMOVE_UNIT" = "1" ] && [ ! -w "$(dirname "$SOAI_UNINSTALL_UNIT_PATH")" ]; then
        needs_root=1
    fi
    if [ "$SOAI_UNINSTALL_REMOVE_COMMAND" = "1" ] && [ ! -w "$(dirname "$SOAI_UNINSTALL_COMMAND_PATH")" ]; then
        needs_root=1
    fi
    if [ "$needs_root" = "0" ]; then
        return 0
    fi
    soai_uninstall__status "Root privileges are required to remove ${SOAI_UNINSTALL_ROOT}."
    local -a elevated_uninstall_command=(bash "$SOAI_UNINSTALL_SCRIPT_PATH" "$@" --yes)
    if command -v sudo >/dev/null 2>&1 && sudo -v; then
        if soai_uninstall__sudo_permits_command "${elevated_uninstall_command[@]}"; then
            exec sudo -- "${elevated_uninstall_command[@]}"
        fi
        if command -v su >/dev/null 2>&1 \
            && soai_uninstall__sudo_permits_command su -s /bin/bash root -c true; then
            exec sudo su -s /bin/bash root -c "$(soai_uninstall__root_shell_command "${elevated_uninstall_command[@]}")"
        fi
    fi
    if command -v su >/dev/null 2>&1 && (exec 3<>/dev/tty) 2>/dev/null; then
        soai_uninstall__run_with_su "${elevated_uninstall_command[@]}"
    fi
    soai_uninstall__die "Root privileges are required to remove ${SOAI_UNINSTALL_ROOT}, but neither sudo nor su can provide them. Run the uninstaller as root."
}

soai_uninstall__sudo_permits_command() {
    local sudo_probe_output=""
    if sudo_probe_output="$(LC_ALL=C sudo -n -l -- "$@" 2>&1)"; then
        return 0
    fi
    case "$sudo_probe_output" in
        *"a password is required"*|*"interactive authentication is required"*) return 0 ;;
    esac
    return 1
}

soai_uninstall__root_shell_command() {
    printf '%q ' env "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" "$@"
}

soai_uninstall__run_with_su() {
    local started_directory=""
    started_directory="$(mktemp -d)" || soai_uninstall__die "Could not create a temporary directory for root privilege elevation."
    local root_command=""
    root_command="$(printf '%q ' touch -- "${started_directory}/started")&& exec $(soai_uninstall__root_shell_command "$@")"
    local attempt=1
    local status=0
    while [ "$attempt" -le 3 ]; do
        soai_uninstall__status "Enter the root password for su (attempt ${attempt}/3)."
        status=0
        su -s /bin/bash root -c "$root_command" </dev/tty || status=$?
        if [ -e "${started_directory}/started" ] || [ "$status" -gt 128 ]; then
            rm -rf -- "$started_directory"
            exit "$status"
        fi
        attempt=$((attempt + 1))
    done
    rm -rf -- "$started_directory"
    soai_uninstall__status "Could not obtain root privileges through su."
}

soai_uninstall__remove_service() {
    if [ "$SOAI_UNINSTALL_REMOVE_UNIT" != "1" ]; then
        return 0
    fi
    soai_uninstall__status "Removing the SoAI systemd service..."
    if command -v systemctl >/dev/null 2>&1; then
        systemctl disable --now soai.service >/dev/null 2>&1 || true
    fi
    rm -f -- "$SOAI_UNINSTALL_UNIT_PATH" || soai_uninstall__die "Failed to remove ${SOAI_UNINSTALL_UNIT_PATH}."
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload >/dev/null 2>&1 || true
        systemctl reset-failed soai.service >/dev/null 2>&1 || true
    fi
}

soai_uninstall__remove_command() {
    if [ "$SOAI_UNINSTALL_REMOVE_COMMAND" != "1" ]; then
        return 0
    fi
    if ! soai_uninstall__command_belongs_to_root; then
        soai_uninstall__die "Refusing to remove a SoAI command that no longer belongs to this installation: ${SOAI_UNINSTALL_COMMAND_PATH}"
    fi
    rm -f -- "$SOAI_UNINSTALL_COMMAND_PATH" || soai_uninstall__die "Failed to remove ${SOAI_UNINSTALL_COMMAND_PATH}."
}

soai_uninstall__require_purge_lock_identity() {
    if [ -L "$SOAI_UNINSTALL_PURGE_LOCK" ] || [ ! -f "$SOAI_UNINSTALL_PURGE_LOCK" ] \
        || [ -s "$SOAI_UNINSTALL_PURGE_LOCK" ] || [ ! "$SOAI_UNINSTALL_PURGE_LOCK" -ef "/proc/self/fd/${SOAI_UNINSTALL_PURGE_DESCRIPTOR}" ]; then
        soai_uninstall__die "The restart purge lock changed. Stop SoAI and retry the uninstall."
    fi
}

soai_uninstall__remove_targets() {
    local path=""
    for path in "${SOAI_UNINSTALL_TARGETS[@]:-}"; do
        if [ -z "$path" ]; then
            continue
        fi
        case "$path" in
            "${SOAI_UNINSTALL_ROOT}"/*) ;;
            *) soai_uninstall__die "Refusing to remove a path outside the installation: ${path}" ;;
        esac
        if [ "$path" = "$SOAI_UNINSTALL_PURGE_LOCK" ]; then
            soai_uninstall__require_purge_lock_identity
            rm -f -- "$path" || soai_uninstall__die "Failed to remove: ${path}"
        else
            rm -rf -- "$path" || soai_uninstall__die "Failed to remove: ${path}"
        fi
    done
}

soai_uninstall__finish_root() {
    if [ -z "$(find "$SOAI_UNINSTALL_ROOT" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
        if rmdir "$SOAI_UNINSTALL_ROOT" 2>/dev/null; then
            soai_uninstall__status "Removed the SoAI installation directory: ${SOAI_UNINSTALL_ROOT}"
            return 0
        fi
        soai_uninstall__status "SoAI files were removed but the empty directory remains: ${SOAI_UNINSTALL_ROOT}"
        return 0
    fi
    soai_uninstall__status "Kept ${SOAI_UNINSTALL_ROOT} because it still contains:"
    find "$SOAI_UNINSTALL_ROOT" -mindepth 1 -maxdepth 1 -printf "  - %f\n" >&2
}

soai_uninstall__main() {
    soai_uninstall__parse_arguments "$@"
    soai_uninstall__require_supported_platform
    soai_uninstall__require_removable_root
    soai_uninstall__require_soai_root
    soai_uninstall__resolve_edition
    if soai_uninstall__instance_is_running; then
        soai_uninstall__die "SoAI is running from ${SOAI_UNINSTALL_ROOT}. Stop it first, then run uninstall_soai_linux.sh again."
    fi
    if soai_uninstall__unit_belongs_to_root; then
        SOAI_UNINSTALL_REMOVE_UNIT=1
    fi
    if soai_uninstall__command_belongs_to_root; then
        SOAI_UNINSTALL_REMOVE_COMMAND=1
    fi
    soai_uninstall__collect_targets
    soai_uninstall__print_plan
    if [ "$SOAI_UNINSTALL_DRY_RUN" = "1" ]; then
        soai_uninstall__status "Dry run completed. Nothing was changed."
        return 0
    fi
    soai_uninstall__confirm
    soai_uninstall__elevate_if_required "$@"
    if [ -n "$SOAI_UNINSTALL_PURGE_LOCK" ]; then
        exec {SOAI_UNINSTALL_PURGE_DESCRIPTOR}< "$SOAI_UNINSTALL_PURGE_LOCK" || soai_uninstall__die "Cannot open the restart purge lock."
        flock -n "$SOAI_UNINSTALL_PURGE_DESCRIPTOR" || soai_uninstall__die "Cannot acquire the restart purge lock. Stop SoAI and retry the uninstall."
        soai_uninstall__require_purge_lock_identity
    fi
    soai_uninstall__remove_service
    soai_uninstall__remove_command
    soai_uninstall__remove_targets
    soai_uninstall__finish_root
    soai_uninstall__status "SoAI uninstall completed."
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    soai_uninstall__main "$@"
fi
