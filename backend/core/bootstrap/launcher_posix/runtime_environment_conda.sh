#!/usr/bin/env bash
# SoAI - POSIX launcher Conda runtime provisioning [backend/core/bootstrap/launcher_posix/runtime_environment_conda.sh]
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

SOAI_MANAGED_RUNTIME_SETUPTOOLS_VERSION="84.2.1"
SOAI_MANAGED_RUNTIME_PYTHON_VERSION="3.13.18"
SOAI_MANAGED_RUNTIME_OPENSSL_VERSION="3.6.5"
SOAI_MANAGED_RUNTIME_OPENSSL_LTS_VERSION="3.5.9"

soai_managed_runtime__outdated_security_packages() {
    local env_dir="$1"
    local security_probe="import importlib.metadata
import platform
import re
import ssl
import sys
required_python = tuple(map(int, sys.argv[1].split('.')))
openssl_match = re.fullmatch(r'OpenSSL ([0-9]+)\.([0-9]+)\.([0-9]+)(?: [^\r\n]+)?', ssl.OPENSSL_VERSION)
if openssl_match is None:
    sys.exit('Unsupported TLS runtime identity. Repair the managed runtime with a supported stable OpenSSL release.')
openssl_version = tuple(map(int, openssl_match.groups()))
if openssl_version[0] != 3 or openssl_version[1] > 6:
    sys.exit('Unqualified OpenSSL branch. Retain this runtime and select a supported OpenSSL 3.5 or 3.6 runtime before continuing.')
required_openssl = sys.argv[3] if openssl_version[:2] == (3, 5) else sys.argv[2]
python_outdated = sys.version_info[:3] < required_python
openssl_outdated = openssl_version < tuple(map(int, required_openssl.split('.')))
crypto_target = None
crypto_outdated = False
if sys.platform == 'darwin' and platform.machine() == 'x86_64':
    with open(sys.argv[4], encoding='utf-8') as requirements:
        crypto_pins = [line.strip().split('=', 1)[1] for line in requirements if line.startswith('cryptography=')]
    if len(crypto_pins) != 1 or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', crypto_pins[0]) is None:
        sys.exit('The Intel macOS cryptography binary package pin is missing or invalid.')
    crypto_target = crypto_pins[0]
    try:
        installed_crypto = importlib.metadata.version('cryptography')
    except importlib.metadata.PackageNotFoundError:
        crypto_outdated = True
    else:
        if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', installed_crypto) is None:
            sys.exit('The installed cryptography version could not be qualified. Repair the managed runtime before continuing.')
        crypto_outdated = tuple(map(int, installed_crypto.split('.'))) < tuple(map(int, crypto_target.split('.')))
if python_outdated or openssl_outdated or crypto_outdated:
    python_target = sys.argv[1] if python_outdated else '.'.join(map(str, sys.version_info[:3]))
    openssl_target = required_openssl if openssl_outdated else '.'.join(map(str, openssl_version))
    print('python=' + python_target)
    print('openssl=' + openssl_target)
    if crypto_outdated:
        print('cryptography=' + crypto_target)"
    "${env_dir}/bin/python" -B -c "$security_probe" "$SOAI_MANAGED_RUNTIME_PYTHON_VERSION" "$SOAI_MANAGED_RUNTIME_OPENSSL_VERSION" "$SOAI_MANAGED_RUNTIME_OPENSSL_LTS_VERSION" "${SOAI_LAUNCHER_MODULE_DIR}/darwin_x64_conda_runtime_packages.txt"
}

soai_managed_runtime__ensure_security_updates() {
    local env_dir="$1"
    local state_dir="$2"
    local micromamba_version="$3"
    local offline_mode="$4"
    local outdated_packages=""
    outdated_packages="$(soai_managed_runtime__outdated_security_packages "$env_dir")" || {
        soai_managed_runtime__die "The managed runtime security versions could not be inspected. Repair its Python runtime before continuing." || return 1
    }
    if [ -z "$outdated_packages" ]; then
        return 0
    fi
    if [ "$offline_mode" = "1" ]; then
        soai_managed_runtime__die "STAY_OFFLINE=true but the managed Python, OpenSSL or required binary package needs a security update. Disable STAY_OFFLINE and run once online." || return 1
    fi
    local micromamba_bin=""
    micromamba_bin="$(soai_managed_runtime__ensure_micromamba "$state_dir" "$micromamba_version" "$offline_mode")" || return 1
    local mamba_root="${state_dir}/managed_runtime/mamba_root"
    mkdir -p "$mamba_root" || return 1
    local -a security_packages=()
    local package_name=""
    while IFS= read -r package_name; do
        if [[ "$package_name" =~ ^(python|openssl|cryptography)=[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
            security_packages+=("$package_name")
        else
            soai_managed_runtime__die "The managed runtime security probe returned an invalid package identity." || return 1
        fi
    done <<< "$outdated_packages"
    if ! soai_managed_runtime__run_conda_package_command "$env_dir" "$mamba_root" "$micromamba_bin" install -y -p "$env_dir" \
            --root-prefix "$mamba_root" \
            --no-rc \
            --override-channels \
            -c conda-forge \
            "${security_packages[@]}"; then
        soai_managed_runtime__die "The managed runtime security update failed. Existing application data was retained; rerun online to complete runtime preparation." || return 1
    fi
    outdated_packages="$(soai_managed_runtime__outdated_security_packages "$env_dir")" || {
        soai_managed_runtime__die "The managed runtime security versions could not be inspected after installation." || return 1
    }
    if [ -n "$outdated_packages" ]; then
        soai_managed_runtime__die "The managed runtime did not pass its Python and OpenSSL security-version verification after installation." || return 1
    fi
}

soai_managed_runtime__tls_smoke_check() {
    local env_dir="$1"
    if [ -z "$env_dir" ] || [ ! -x "${env_dir}/bin/python" ]; then
        return 0
    fi
    "${env_dir}/bin/python" -c "import ssl, urllib.request; ctx=ssl.create_default_context(); resp=urllib.request.urlopen('https://example.com', context=ctx, timeout=10); print(getattr(resp,'status',None) or 0)" >/dev/null 2>&1 || return 1
    return 0
}

soai_managed_runtime__ffmpeg_build() {
    case "$1" in
        linux-64) printf '%s\n' 'lgpl_hba35b7a_0' ;;
        linux-aarch64) printf '%s\n' 'lgpl_h36263f1_0' ;;
        osx-64) printf '%s\n' 'lgpl_hc8c78c0_0' ;;
        osx-arm64) printf '%s\n' 'lgpl_ha3d7a35_0' ;;
        *) return 1 ;;
    esac
}

soai_managed_runtime__missing_posix_cli_binaries() {
    local env_dir="$1"
    local offline_mode="$2"
    if [ -z "$env_dir" ] || [ ! -d "$env_dir" ]; then
        soai_managed_runtime__die "Managed env dir is missing: ${env_dir}" || return 1
    fi
    local platform
    platform="$(soai_managed_runtime__detect_platform)" || return 1
    case "$platform" in
        linux-64|linux-aarch64|osx-64|osx-arm64) ;;
        *) return 0 ;;
    esac
    local -a required_binaries=(rg sed awk grep find xargs jq curl wget ffmpeg ffprobe)
    local -a missing_binaries=()
    local binary_name=""
    for binary_name in "${required_binaries[@]}"; do
        if [ ! -x "${env_dir}/bin/${binary_name}" ]; then
            missing_binaries+=("$binary_name")
        fi
    done
    if [ "$offline_mode" != "1" ]; then
        local ffmpeg_build
        ffmpeg_build="$(soai_managed_runtime__ffmpeg_build "$platform")" || return 1
        if [ ! -f "${env_dir}/conda-meta/ffmpeg-9.1.0-${ffmpeg_build}.json" ]; then
            missing_binaries+=("ffmpeg-9.1.0")
        fi
    fi
    if [ "${#missing_binaries[@]}" -gt 0 ]; then
        printf '%s' "${missing_binaries[*]}"
    fi
}

soai_managed_runtime__ensure_posix_cli_dependencies() {
    local env_dir="$1"
    local state_dir="$2"
    local micromamba_version="${3:-}"
    local offline_mode="${4:-0}"
    local missing_binaries=""
    missing_binaries="$(soai_managed_runtime__missing_posix_cli_binaries "$env_dir" "$offline_mode")" || return 1
    if [ -z "$missing_binaries" ]; then
        return 0
    fi
    if [ "$offline_mode" = "1" ]; then
        soai_managed_runtime__die "STAY_OFFLINE=true but POSIX CLI dependencies are missing from the managed env (${missing_binaries}). Disable STAY_OFFLINE and run once online." || return 1
    fi
    local platform
    local ffmpeg_build
    platform="$(soai_managed_runtime__detect_platform)" || return 1
    ffmpeg_build="$(soai_managed_runtime__ffmpeg_build "$platform")" || return 1
    local micromamba_bin
    micromamba_bin="$(soai_managed_runtime__ensure_micromamba "$state_dir" "$micromamba_version" "$offline_mode")" || return 1
    local mamba_root="${state_dir}/managed_runtime/mamba_root"
    if ! mkdir -p "$mamba_root"; then
        soai_managed_runtime__die "Failed to create mamba root: ${mamba_root}" || return 1
    fi
    if ! soai_managed_runtime__run_conda_package_command "$env_dir" "$mamba_root" "${micromamba_bin}" install -y -p "$env_dir" \
            --root-prefix "$mamba_root" \
            --no-rc \
            --override-channels \
            -c conda-forge \
            ripgrep sed gawk grep findutils jq curl wget "ffmpeg=9.1.0=${ffmpeg_build}"; then
        soai_managed_runtime__die "micromamba POSIX CLI dependency install failed at: ${env_dir}" || return 1
    fi
    missing_binaries="$(soai_managed_runtime__missing_posix_cli_binaries "$env_dir" "$offline_mode")" || return 1
    if [ -n "$missing_binaries" ]; then
        soai_managed_runtime__die "Managed POSIX CLI dependencies are still missing after installation (${missing_binaries}). Rerun SoAI setup to repair the managed environment." || return 1
    fi
}

soai_managed_runtime__python_build_dependencies_match() {
    local env_dir="$1"
    [ -x "${env_dir}/bin/python" ] || return 1
    "${env_dir}/bin/python" -B -c "import pip, setuptools, wheel; raise SystemExit(0 if setuptools.__version__ == '${SOAI_MANAGED_RUNTIME_SETUPTOOLS_VERSION}' else 1)" >/dev/null 2>&1
}

soai_managed_runtime__ensure_python_build_dependencies() {
    local env_dir="$1"
    local state_dir="$2"
    local micromamba_version="${3:-}"
    local offline_mode="${4:-0}"
    if [ -z "$env_dir" ] || [ ! -x "${env_dir}/bin/python" ]; then
        soai_managed_runtime__die "Managed env python is missing for build dependency validation: ${env_dir}" || return 1
    fi
    if soai_managed_runtime__python_build_dependencies_match "$env_dir"; then
        return 0
    fi
    if [ "$offline_mode" = "1" ]; then
        soai_managed_runtime__die "STAY_OFFLINE=true but managed Python build dependencies are missing from the managed env. Disable STAY_OFFLINE and run once online." || return 1
    fi
    local micromamba_bin
    micromamba_bin="$(soai_managed_runtime__ensure_micromamba "$state_dir" "$micromamba_version" "$offline_mode")" || return 1
    local mamba_root="${state_dir}/managed_runtime/mamba_root"
    if ! mkdir -p "$mamba_root"; then
        soai_managed_runtime__die "Failed to create mamba root: ${mamba_root}" || return 1
    fi
    if ! soai_managed_runtime__run_conda_package_command "$env_dir" "$mamba_root" "${micromamba_bin}" install -y -p "$env_dir" \
            --root-prefix "$mamba_root" \
            --no-rc \
            --override-channels \
            -c conda-forge \
            pip "setuptools=${SOAI_MANAGED_RUNTIME_SETUPTOOLS_VERSION}" wheel; then
        soai_managed_runtime__die "micromamba Python build dependency install failed at: ${env_dir}" || return 1
    fi
}

soai_managed_runtime__env_python_matches_version() {
    local env_dir="$1"
    local python_version="$2"
    if [ -z "$env_dir" ] || [ -z "$python_version" ] || [ ! -x "${env_dir}/bin/python" ]; then
        return 1
    fi
    local expected_major="${python_version%%.*}"
    local remaining_version="${python_version#*.}"
    if [ "$remaining_version" = "$python_version" ]; then
        return 1
    fi
    local expected_minor="${remaining_version%%.*}"
    local expected_major_minor="${expected_major}.${expected_minor}"
    if [ -z "$expected_major_minor" ] || [ "$expected_major_minor" = "." ]; then
        return 1
    fi
    local actual_major_minor=""
    actual_major_minor="$("${env_dir}/bin/python" -B -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>/dev/null)" || return 1
    [ "$actual_major_minor" = "$expected_major_minor" ]
}

soai_managed_runtime__remove_default_env() {
    local env_dir="$1"
    if [ -z "$env_dir" ] || [ -z "${SCRIPT_DIR:-}" ]; then
        return 1
    fi
    local env_parent=""
    env_parent="$(cd "$(dirname "$env_dir")" 2>/dev/null && pwd -P)" || return 1
    local script_root=""
    script_root="$(cd "$SCRIPT_DIR" 2>/dev/null && pwd -P)" || return 1
    local env_abs="${env_parent}/$(basename "$env_dir")"
    if [ "$env_abs" != "${script_root}/soai_main_venv" ]; then
        return 1
    fi
    rm -rf "$env_abs"
}

soai_managed_runtime__environment_packages_are_current() {
    local env_dir="$1"
    local python_version="$2"
    local offline_mode="$3"
    soai_managed_runtime__is_conda_env_dir "$env_dir" || return 1
    soai_managed_runtime__env_python_matches_version "$env_dir" "$python_version" || return 1
    local outdated_packages=""
    outdated_packages="$(soai_managed_runtime__outdated_security_packages "$env_dir")" || return 1
    [ -z "$outdated_packages" ] || return 1
    soai_managed_runtime__sqlite_runtime_matches "$env_dir" || return 1
    local missing_binaries=""
    missing_binaries="$(soai_managed_runtime__missing_posix_cli_binaries "$env_dir" "$offline_mode")" || return 1
    [ -z "$missing_binaries" ] || return 1
    soai_managed_runtime__tesseract_is_valid "$env_dir" || return 1
    soai_managed_runtime__python_build_dependencies_match "$env_dir"
}

soai_managed_runtime__prepare_environment_components() {
    local env_dir="$1"
    local state_dir="$2"
    local micromamba_version="$3"
    local offline_mode="$4"
    soai_managed_runtime__ensure_security_updates "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
    soai_managed_runtime__ensure_env_uses_system_ca "$env_dir"
    soai_managed_runtime__ensure_sqlite_runtime "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
    soai_managed_runtime__ensure_posix_cli_dependencies "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
    soai_managed_runtime__ensure_tesseract "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
    soai_managed_runtime__ensure_python_build_dependencies "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
    soai_managed_runtime__ensure_security_updates "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || return 1
}

soai_managed_runtime_ensure_env() {
    local env_dir="$1"
    local python_version="$2"
    local state_dir="$3"
    local lock_base="$4"
    local micromamba_version="${5:-}"
    local offline_mode="${6:-0}"
    local runtime_scope="${7:-full}"
    if [ -z "$env_dir" ] || [ -z "$python_version" ] || [ -z "$state_dir" ] || [ -z "$lock_base" ]; then
        soai_managed_runtime__die "Invalid managed runtime arguments." || return 1
    fi
    case "$runtime_scope" in
        full|certificates|none) ;;
        *) soai_managed_runtime__die "Invalid managed runtime mutation scope." || return 1 ;;
    esac
    if ! mkdir -p "$state_dir" "$lock_base"; then
        soai_managed_runtime__die "Failed to create managed runtime dirs." || return 1
    fi
    local lock_dir="${lock_base}/soai.managed_runtime.lock.d"
    if ! soai_managed_runtime__acquire_lock_dir "$lock_dir"; then
        return 1
    fi
    local lock_released=0
    soai_managed_runtime__release_lock_dir_once() {
        if [ "$lock_released" = "0" ]; then
            lock_released=1
            soai_managed_runtime__release_lock_dir "$lock_dir"
        fi
    }
    if [ "$runtime_scope" != full ]; then
        if ! soai_managed_runtime__environment_packages_are_current "$env_dir" "$python_version" "$offline_mode"; then
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "Managed runtime packages are missing, outdated or failed verification outside this update's protected state. Restore the update and rerun the installer to protect the complete runtime before repairing it." || return 1
        fi
        if [ "$runtime_scope" = certificates ]; then
            soai_managed_runtime__ensure_env_uses_system_ca "$env_dir"
        fi
        soai_managed_runtime__release_lock_dir_once
        return 0
    fi
    if soai_managed_runtime__is_conda_env_dir "$env_dir"; then
        if ! soai_managed_runtime__env_python_matches_version "$env_dir" "$python_version"; then
            if [ "$offline_mode" = "1" ]; then
                soai_managed_runtime__release_lock_dir_once
                soai_managed_runtime__die "STAY_OFFLINE=true but managed env Python version does not match ${python_version}. Disable STAY_OFFLINE and run once online." || return 1
            fi
            soai_managed_runtime__require_conda_package_space "$env_dir" "${state_dir}/managed_runtime/mamba_root" || {
                soai_managed_runtime__release_lock_dir_once
                return 1
            }
            soai_managed_runtime__remove_default_env "$env_dir" || {
                soai_managed_runtime__release_lock_dir_once
                soai_managed_runtime__die "Managed env Python version does not match ${python_version}. Delete the stale env and re-run: ${env_dir}" || return 1
            }
        else
            soai_managed_runtime__prepare_environment_components "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || {
                soai_managed_runtime__release_lock_dir_once
                return 1
            }
            soai_managed_runtime__release_lock_dir_once
            return 0
        fi
    fi
    if [ -e "$env_dir" ] && [ ! -d "$env_dir" ]; then
        soai_managed_runtime__release_lock_dir_once
        soai_managed_runtime__die "Environment path exists but is not a directory: ${env_dir}" || return 1
    fi
    if [ -x "${env_dir}/bin/python" ] && [ ! -d "${env_dir}/conda-meta" ]; then
        if [ "$offline_mode" != "1" ]; then
            soai_managed_runtime__require_conda_package_space "$env_dir" "${state_dir}/managed_runtime/mamba_root" || {
                soai_managed_runtime__release_lock_dir_once
                return 1
            }
        fi
        if [ "$offline_mode" != "1" ] && soai_managed_runtime__remove_default_env "$env_dir"; then
            :
        else
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "Legacy venv detected at ${env_dir}. Delete it and re-run (SoAI uses managed conda envs only)." || return 1
        fi
    fi
    if [ -d "$env_dir" ] && ! soai_managed_runtime__is_conda_env_dir "$env_dir"; then
        if [ "$offline_mode" != "1" ]; then
            soai_managed_runtime__require_conda_package_space "$env_dir" "${state_dir}/managed_runtime/mamba_root" || {
                soai_managed_runtime__release_lock_dir_once
                return 1
            }
        fi
        if [ "$offline_mode" != "1" ] && soai_managed_runtime__remove_default_env "$env_dir"; then
            :
        else
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "Invalid managed env directory detected at ${env_dir}. Delete it and re-run." || return 1
        fi
    fi
    local micromamba_bin=""
    if [ "$offline_mode" = "1" ]; then
        micromamba_bin="$(soai_managed_runtime__ensure_micromamba "$state_dir" "$micromamba_version" "$offline_mode")" || {
            soai_managed_runtime__release_lock_dir_once
            return 1
        }
        soai_managed_runtime__release_lock_dir_once
        soai_managed_runtime__die "STAY_OFFLINE=true and micromamba is ready, but the managed Python environment is missing. Disable STAY_OFFLINE once to acquire the separately provisioned environment packages." || return 1
    fi
    micromamba_bin="$(soai_managed_runtime__ensure_micromamba "$state_dir" "$micromamba_version" "$offline_mode")" || {
        soai_managed_runtime__release_lock_dir_once
        return 1
    }
    local mamba_root="${state_dir}/managed_runtime/mamba_root"
    if ! mkdir -p "$mamba_root"; then
        soai_managed_runtime__release_lock_dir_once
        soai_managed_runtime__die "Failed to create mamba root: ${mamba_root}" || return 1
    fi
    if ! soai_managed_runtime__run_conda_package_command "$env_dir" "$mamba_root" "${micromamba_bin}" create -y -p "$env_dir" \
            --root-prefix "$mamba_root" \
            --no-rc \
            --override-channels \
            -c conda-forge \
            "python=${python_version}" "openssl=${SOAI_MANAGED_RUNTIME_OPENSSL_VERSION}" pip "setuptools=${SOAI_MANAGED_RUNTIME_SETUPTOOLS_VERSION}" wheel; then
        soai_managed_runtime__release_lock_dir_once
        soai_managed_runtime__die "micromamba env creation failed at: ${env_dir}" || return 1
    fi
    local platform
    platform="$(soai_managed_runtime__detect_platform)" || {
        soai_managed_runtime__release_lock_dir_once
        return 1
    }
    local conda_requirements_path=""
    case "$platform" in
        linux-aarch64|osx-arm64)
            conda_requirements_path="${SOAI_LAUNCHER_MODULE_DIR}/arm64_conda_runtime_packages.txt"
            ;;
        osx-64)
            conda_requirements_path="${SOAI_LAUNCHER_MODULE_DIR}/darwin_x64_conda_runtime_packages.txt"
            ;;
        *) ;;
    esac
    if [ -n "$conda_requirements_path" ]; then
        if [ ! -f "$conda_requirements_path" ]; then
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "Managed runtime conda requirements are missing: ${conda_requirements_path}" || return 1
        fi
        local -a conda_packages=()
        local conda_package=""
        while IFS= read -r conda_package || [ -n "$conda_package" ]; do
            if [ -n "$conda_package" ]; then
                conda_packages+=("$conda_package")
            fi
        done < "$conda_requirements_path"
        if [ "${#conda_packages[@]}" -eq 0 ]; then
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "Managed runtime conda requirements are empty: ${conda_requirements_path}" || return 1
        fi
        if ! soai_managed_runtime__run_conda_package_command "$env_dir" "$mamba_root" "${micromamba_bin}" install -y -p "$env_dir" \
                --root-prefix "$mamba_root" \
                --no-rc \
                --override-channels \
                -c conda-forge \
                "${conda_packages[@]}"; then
            soai_managed_runtime__release_lock_dir_once
            soai_managed_runtime__die "micromamba platform runtime package install failed (${platform})." || return 1
        fi
    fi
    soai_managed_runtime__prepare_environment_components "$env_dir" "$state_dir" "$micromamba_version" "$offline_mode" || {
        soai_managed_runtime__release_lock_dir_once
        return 1
    }
    soai_managed_runtime__release_lock_dir_once
    if [ ! -x "${env_dir}/bin/python" ]; then
        soai_managed_runtime__die "Managed env is invalid: ${env_dir}/bin/python missing." || return 1
    fi
    if ! soai_managed_runtime__env_python_matches_version "$env_dir" "$python_version"; then
        soai_managed_runtime__die "Managed env is invalid: Python version does not match ${python_version}." || return 1
    fi
    if [ "$offline_mode" != "1" ]; then
        if ! soai_managed_runtime__tls_smoke_check "$env_dir"; then
            echo "WARNING: Managed env TLS verification check failed (HTTPS). If RAG/web fetching fails with CERTIFICATE_VERIFY_FAILED, set SSL_CERT_FILE to your system CA bundle." >&2
        fi
    fi
}
