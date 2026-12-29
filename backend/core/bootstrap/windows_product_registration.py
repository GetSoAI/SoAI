"""SoAI - Synchronize owned Windows installed-version metadata [backend/core/bootstrap/windows_product_registration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.bootstrap.install_target_windows import (
    normalize_windows_install_target,
    validate_windows_install_target,
)
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.filesystem.path_coercion import remove_windows_path_namespace
from core.platform.os import is_windows
from core.system.command_failures import (
    build_command_failure_details,
    raise_process_error_for_result,
)
from core.system.commands import run_argv_capture
from core.tasks.software_update_versions import require_software_update_version
from core.timing.constants import CONTROL_TIMEOUT_SEC

__all__ = ("synchronize_windows_product_version",)

WINDOWS_PRODUCT_VERSION_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
function Test-RegistrationOwnership {
    param([Microsoft.Win32.RegistryKey]$Registration, [string]$Target)
    $location = $Registration.GetValue('InstallLocation', $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    if ($location -isnot [string] -or ![IO.Path]::IsPathRooted($location)) { return $false }
    $registered = [IO.DirectoryInfo]::new($location).FullName.TrimEnd('\')
    return [string]::Equals($registered, $Target, [StringComparison]::OrdinalIgnoreCase)
}
function Get-RegistrationVersion {
    param([Microsoft.Win32.RegistryKey]$Registration)
    if ($Registration.GetValueNames() -notcontains 'DisplayVersion') { return $null }
    if ($Registration.GetValueKind('DisplayVersion') -ne [Microsoft.Win32.RegistryValueKind]::String) {
        throw [IO.InvalidDataException]::new('The installed product version registration has an unsupported value type.')
    }
    return $Registration.GetValue('DisplayVersion', $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
}
$machine = $null
$registration = $null
try {
    $target = [IO.DirectoryInfo]::new($env:SOAI_WINDOWS_PRODUCT_ROOT).FullName.TrimEnd('\')
    $version = $env:SOAI_WINDOWS_PRODUCT_VERSION
    $path = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\SoAI'
    $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, [Microsoft.Win32.RegistryView]::Registry64)
    $registration = $machine.OpenSubKey($path, $false)
    if ($null -ne $registration -and (Test-RegistrationOwnership $registration $target)) {
        $current = Get-RegistrationVersion $registration
        if (![string]::Equals($current, $version, [StringComparison]::Ordinal)) {
            $registration.Dispose()
            $registration = $null
            $registration = $machine.OpenSubKey($path, $true)
            if ($null -ne $registration -and (Test-RegistrationOwnership $registration $target)) {
                $current = Get-RegistrationVersion $registration
                if (![string]::Equals($current, $version, [StringComparison]::Ordinal)) {
                    $registration.SetValue('DisplayVersion', $version, [Microsoft.Win32.RegistryValueKind]::String)
                    $registration.Flush()
                }
            }
        }
    }
} catch {
    $cause = $_.Exception.GetBaseException()
    [Console]::Error.WriteLine($cause.Message)
    if ($cause -is [UnauthorizedAccessException] -or $cause -is [Security.SecurityException]) { exit 5 }
    if ($cause -is [IO.InvalidDataException]) { exit 2 }
    exit 1
} finally {
    if ($null -ne $registration) { $registration.Dispose() }
    if ($null -ne $machine) { $machine.Dispose() }
}
exit 0

"""


def synchronize_windows_product_version(base_path: str, *, product_version: str) -> None:
    if not is_windows():
        return
    version = require_software_update_version(product_version, field="Installed product version")
    target = normalize_windows_install_target(remove_windows_path_namespace(base_path))
    validate_windows_install_target(target, create=False)
    environment = dict(os.environ)
    environment["SOAI_WINDOWS_PRODUCT_ROOT"] = target
    environment["SOAI_WINDOWS_PRODUCT_VERSION"] = version
    command = ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", "-"]
    result = run_argv_capture(
        command,
        stdin_text=WINDOWS_PRODUCT_VERSION_SCRIPT,
        env=environment,
        timeout=CONTROL_TIMEOUT_SEC,
    )
    operation = "bootstrap.windows_product_registration.synchronize_version"
    if result.timed_out:
        raise SoAITimeoutError(
            "Windows application registration timed out. Retry the SoAI installer; existing application data was retained.",
            operation=operation,
            details=build_command_failure_details(argv=command, result=result),
        )
    if result.return_code == 5:
        raise PermissionError(
            "Windows denied access to SoAI's installed application registration. Correct its registry permissions and retry the installer; existing application data was retained."
        )
    if result.return_code == 2:
        raise ValidationError(
            "SoAI's Windows installed-version registration has an invalid value type. Repair the installation with SoAI Setup; existing application data was retained.",
            operation=operation,
            details=build_command_failure_details(argv=command, result=result),
        )
    if result.return_code != 0:
        raise_process_error_for_result(
            argv=command,
            result=result,
            operation=operation,
            message="Windows application registration could not be synchronized. Repair the installation with SoAI Setup; existing application data was retained.",
        )
