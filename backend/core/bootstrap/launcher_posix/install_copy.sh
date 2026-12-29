#!/usr/bin/env bash
# SoAI - POSIX launcher installation copy operations [backend/core/bootstrap/launcher_posix/install_copy.sh]
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

soai_install__validate_existing_manifest_edition() {
    local target="$1"
    local manifest_path="${target}/.soai_install_manifest.json"
    if [ -L "$manifest_path" ]; then
        soai_managed_runtime__die "Existing SoAI install manifest must not be a symbolic link: ${manifest_path}" || return 1
    fi
    if [ ! -f "$manifest_path" ]; then
        if [ -d "${target}/soai_os" ] && [ "$SOAI_EXPLICIT_EDITION" != "soai-os" ]; then
            soai_managed_runtime__die "Existing SoAI OS target cannot be installed as ${SOAI_EXPLICIT_EDITION}: ${target}" || return 1
        fi
        return 0
    fi
    local python_executable=""
    if [ -x "${target}/soai_main_venv/bin/python" ]; then
        python_executable="${target}/soai_main_venv/bin/python"
    elif [ -x "${SOAI_EXPLICIT_ROOT}/soai_main_venv/bin/python" ]; then
        python_executable="${SOAI_EXPLICIT_ROOT}/soai_main_venv/bin/python"
    else
        python_executable="$(command -v python3 || true)"
    fi
    if [ -z "$python_executable" ]; then
        soai_managed_runtime__die "Python 3 is required to validate the existing SoAI install edition." || return 1
    fi
    if ! "$python_executable" -c 'import json,sys; payload=json.load(open(sys.argv[1],encoding="utf-8")); assert isinstance(payload,dict) and payload.get("schema_version")==1 and payload.get("product")=="SoAI" and payload.get("edition") in {"soai-core","soai-os"} and payload.get("edition")==sys.argv[2]' "$manifest_path" "$SOAI_EXPLICIT_EDITION" 2>/dev/null; then
        soai_managed_runtime__die "Existing SoAI install edition does not match requested edition ${SOAI_EXPLICIT_EDITION}: ${target}" || return 1
    fi
}

soai_install__write_manifest() {
    local target="$1"
    local source="$2"
    local tmp_path="${target}/.soai_install_manifest.json.$$.$RANDOM.tmp"
    local timestamp
    timestamp="$(soai_install__utc_now)"
    if ! cat > "$tmp_path" <<MANIFEST_JSON
{
  "schema_version": 1,
  "product": "SoAI",
  "edition": "$(soai_install__json_escape "$SOAI_EXPLICIT_EDITION")",
  "version": "$(soai_install__json_escape "$SOAI_EXPLICIT_PRODUCT_VERSION")",
  "core_version": "$(soai_install__json_escape "$SOAI_EXPLICIT_CORE_VERSION")",
  "installed_at": "${timestamp}",
  "source": "$(soai_install__json_escape "$source")",
  "target": "$(soai_install__json_escape "$target")"
}
MANIFEST_JSON
    then
        soai_managed_runtime__die "Failed to write install manifest: ${tmp_path}" || return 1
    fi
    mv -f "$tmp_path" "${target}/.soai_install_manifest.json" || return 1
}

soai_install__write_in_progress_marker() {
    local marker="$1/.soai_install_in_progress"
    if [ -L "$marker" ] || { [ -e "$marker" ] && [ ! -f "$marker" ]; }; then
        soai_managed_runtime__die "The installation marker must be a regular file: ${marker}" || return 1
    fi
    if [ ! -f "$marker" ]; then
        (set -C; printf "%s\n" "$(soai_install__utc_now)" > "$marker") || return 1
    fi
}

soai_install__clear_in_progress_marker() {
    local target="$1"
    if [ "${SOAI_INSTALL_EXISTING_INSTALLATION:-0}" = 1 ] || [ "${2:-}" = completed ]; then
        rm -f "${target}/.soai_install_in_progress" || return 1
    fi
}

soai_install__finish_payload() {
    local target="$1"
    if [ "${SOAI_INSTALL_EXISTING_INSTALLATION:-0}" = 1 ]; then
        soai_install__write_manifest "$target" "$SCRIPT_DIR" || return 1
        soai_install__upgrade_operation "$target" finish || return 1
    else
        soai_install__upgrade_operation "$target" finish || return 1
        soai_install__write_manifest "$target" "$SCRIPT_DIR" || return 1
    fi
}

soai_install__run_target_install_deps() {
    local target="$1"
    shift
    local SOAI_INSTALL_CONTROL_PYTHON="${SOAI_VENV_PATH}/bin/python"
    export SOAI_INSTALL_CONTROL_PYTHON
    local -a args=("install-deps")
    if [ "$SOAI_INSTALL_JSON_EVENTS" = "1" ]; then
        args+=("--json-events")
    fi
    if [ -n "$SOAI_INSTALL_STATUS_FILE" ]; then
        args+=("--status-file" "$SOAI_INSTALL_STATUS_FILE")
    fi
    if [ "${SOAI_INSTALL_SILENT:-0}" = "1" ]; then
        args+=("--silent")
    fi
    local fresh_target=0
    if [ "${SOAI_INSTALL_EXISTING_INSTALLATION:-0}" != 1 ]; then
        fresh_target=1
    fi
    if [ "${SOAI_INSTALL_UI_ENABLED:-0}" = 1 ]; then
        soai_install_ui__stop
    fi
    if [ "${SOAI_INSTALL_UI_ENABLED:-0}" = 1 ]; then
        SOAI_INSTALL_UI_PARENT=1 SOAI_INSTALL_LOCK_HELD_PATH="$SOAI_INSTALL_LOCK_DIR" \
            SOAI_INSTALL_FRESH_TARGET="$fresh_target" \
            soai_install_ui__delegate "${target}/${SOAI_EXPLICIT_LAUNCHER_RELATIVE_PATH}" "${args[@]}" "$@"
    else
        SOAI_INSTALL_LOCK_HELD_PATH="$SOAI_INSTALL_LOCK_DIR" SOAI_INSTALL_FRESH_TARGET="$fresh_target" \
            "${target}/${SOAI_EXPLICIT_LAUNCHER_RELATIVE_PATH}" "${args[@]}" "$@"
    fi
}

soai_install__install_to_target() {
    local target="$1"
    SOAI_INSTALL_PREVIOUS_DIRECTORY=""
    SOAI_INSTALL_EXISTING_INSTALLATION=0
    shift
    local target_name
    target_name="$(basename "$target")"
    if [ "$target_name" = "." ] || [ "$target_name" = ".." ] || [ "$target_name" = "/" ] || [ -z "$target_name" ]; then
        soai_managed_runtime__die "Install target must name a concrete SoAI directory: ${target}" || return 1
    fi
    soai_install__reject_control_chars "--target" "$target" || return 1
    local target_parent
    target_parent="$(dirname "$target")"
    if ! mkdir -p "$target_parent"; then
        soai_managed_runtime__die "Failed to create install target parent directory: ${target_parent}" || return 1
    fi
    target="$(cd "$target_parent" && printf "%s/%s" "$(pwd -P)" "$target_name")"
    soai_install__validate_target_path "$target" || return 1
    if ! soai_install__recognizable_target "$target"; then
        soai_managed_runtime__die "Install target exists but is not an empty or recognizable SoAI directory: ${target}" || return 1
    fi
    if { [ -f "${target}/backend/main.py" ] || [ -f "${target}/.soai_install_manifest.json" ]; } \
        && [ ! -x "${SOAI_VENV_PATH}/bin/python" ] \
        && [ ! -x "${target}/soai_main_venv/bin/python" ] \
        && [ "$SCRIPT_DIR" != "$target" ] \
        && [ "$SOAI_VENV_PATH" = "${SCRIPT_DIR}/soai_main_venv" ]; then
        if soai_managed_runtime__lock_dir_has_live_owner "${SOAI_LOCKS_PATH}/soai.runtime.lock.d" \
            || soai_managed_runtime__lock_dir_has_live_owner "${SOAI_LOCKS_PATH}/soai.install.lock.d"; then
            soai_managed_runtime__die "The extracted installer is already in use. Wait for its operation to finish before retrying." || return 1
        fi
        local OFFLINE_MODE_ENABLED
        OFFLINE_MODE_ENABLED="$(soai_managed_runtime__read_stay_offline "${SOAI_CONFIG_PATH:-${target}/data/config/config.yaml}" "$target")" || return 1
        soai_launcher__prepare_runtime || return 1
        soai_launcher__run_python_dependency_bootstrap || return 1
    fi
    soai_install__acquire_install_lock "$target" || return 1
    if ! soai_install__validate_existing_manifest_edition "$target"; then
        soai_install__release_install_lock
        return 1
    fi
    if [ -f "${target}/backend/main.py" ] || [ -f "${target}/.soai_install_manifest.json" ]; then
        SOAI_INSTALL_EXISTING_INSTALLATION=1
        if ! soai_install__upgrade_operation "$target" admit; then
            soai_install__release_install_lock
            return 1
        fi
        if soai_install__target_running "$target"; then
            if ! soai_install__upgrade_operation "$target" stop; then
                soai_install__release_install_lock
                soai_managed_runtime__die "SoAI could not be stopped safely for its update. Inspect the shutdown log and retry the installer; its application files and user data were retained." || return 1
            fi
        fi
    fi
    if soai_managed_runtime__lock_dir_has_live_owner "${target}/data/state/locks/soai.runtime.lock.d"; then
        soai_install__release_install_lock
        soai_managed_runtime__die "Refusing to update target while SoAI is starting or running: ${target}" || return 1
    fi
    if soai_install__target_running "$target"; then
        soai_install__release_install_lock
        soai_managed_runtime__die "Refusing to update target while SoAI is running: ${target}" || return 1
    fi
    soai_install__write_in_progress_marker "$target" || {
        soai_install__release_install_lock
        return 1
    }
    soai_install__emit_stage "$target" "install" "copy" "started" "Installing SoAI application files to ${target}..." || {
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    }
    if ! soai_install__copy_tree "$SCRIPT_DIR" "$target"; then
        soai_install__emit_stage "$target" "install" "copy" "failed" "SoAI application file install failed for ${target}." || true
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    fi
    soai_install__emit_stage "$target" "install" "copy" "completed" "SoAI application files are installed at ${target}." || {
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    }
    soai_install__emit_stage "$target" "install" "dependencies" "started" "Provisioning SoAI runtime dependencies in ${target}..." || {
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    }
    if ! soai_install__run_target_install_deps "$target" "$@"; then
        soai_install__emit_stage "$target" "install" "dependencies" "failed" "SoAI runtime dependency provisioning failed in ${target}." || true
        soai_install__rollback_payload "$target" || {
            soai_install__release_install_lock
            return 1
        }
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    fi
    soai_install__emit_stage "$target" "install" "dependencies" "completed" "SoAI runtime dependencies are ready in ${target}." || {
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    }
    soai_install__finish_payload "$target" || {
        soai_install__rollback_payload "$target" || return 1
        soai_install__clear_in_progress_marker "$target"
        soai_install__release_install_lock
        return 1
    }
    soai_install__commit_payload "$target" || {
        soai_install__release_install_lock
        return 1
    }
    soai_install__clear_in_progress_marker "$target" completed || {
        soai_install__release_install_lock
        return 1
    }
    soai_install__release_install_lock
    if [ "${SOAI_INSTALL_FAST:-0}" = "1" ]; then
        soai_install__post_install_fast "$target" || return 1
    fi
    soai_install__emit_stage "$target" "install" "complete" "completed" "SoAI install completed successfully at ${target}." || {
        return 1
    }
}
