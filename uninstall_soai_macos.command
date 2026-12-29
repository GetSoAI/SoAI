#!/bin/bash
# SoAI - macOS Core installation removal [uninstall_soai_macos.command]
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset CDPATH
if [ "$(/usr/bin/uname -s)" != Darwin ]; then
    echo "This uninstaller supports macOS only." >&2
    exit 1
fi
root="$(cd -P -- "$(dirname "$0")" && pwd -P)"
script="$root/uninstall_soai_macos.command"
runtime="$root/soai_main_venv/bin/python"
if [ -L "$0" ] || [ ! "$0" -ef "$script" ] || [ -L "$script" ]; then
    echo "Run the original uninstaller from the SoAI installation." >&2
    exit 1
fi
if [ ! -x "$runtime" ]; then
    echo "Repair the installed SoAI runtime before uninstalling." >&2
    exit 1
fi

exec "$runtime" -I -S -B - "$script" "$@" <<'PYTHON'
import argparse
import contextlib
import fcntl
import json
import os
import pathlib
import plistlib
import stat
import subprocess
import sys
import time

script = pathlib.Path(sys.argv[1])
root = script.parent
manifest = root / ".soai_install_manifest.json"
label = "com.getsoai.soai"
service = "system/" + label
plist = pathlib.Path("/Library/LaunchDaemons") / (label + ".plist")
locks = root / "data/state/locks"
install_lock = locks / "soai.install.lock.d"
instance = root / "data/locks/soai.instance.lock"
purge = root / "restart_purge.sentinel.worker.lock"
managed = (
    "soai.sh", "soai.command", "backend", "frontend", "licenses", "runtime-assets",
    "install_soai_from_release.command", "install_soai_from_release.sh",
    "install_soai_macos.command", "install-soai-from-release.command",
    "install-soai-from-release.sh", "install-soai-macos.command",
    "CHANGE-DATES.md", "COMMERCIAL-LICENSE.md", "COMMERCIAL-LICENSING-AVAILABILITY.md",
    "COMMERCIAL-SUPPORT-TERMS.md", "ORGANIZATION-EVALUATION-TERMS.md",
    "CHANGE_DATES.md", "COMMERCIAL_LICENSE.md", "COMMERCIAL_LICENSING_AVAILABILITY.md",
    "COMMERCIAL_SUPPORT_TERMS.md", "ORGANIZATION_EVALUATION_TERMS.md",
    "DOCUMENTATION.md", "LICENSE.md", "LICENSING.md", "NOTICE", "PRIVACY.md",
    "README.md", "RELEASE_NOTES.md", "SECURITY.md", "requirements.txt",
    "release-info-v1.json", "restart_purge.log",
)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def present(path):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def safe_directory(path):
    require(stat.S_ISDIR(path.lstat().st_mode) and not path.is_mount(),
            f"Unsafe directory or mounted volume: {path}")


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate installation manifest fields.")
    return result


def verify_installation():
    safe_directory(root)
    require(root.parent not in (pathlib.Path("/"), pathlib.Path("/Users"))
            and root != pathlib.Path.home()
            and str(root) not in ("/usr/local", "/Library/LaunchDaemons", "/System/Library")
            and not present(root / ".git"), "Refusing to remove a protected directory.")
    require(stat.S_ISREG(manifest.lstat().st_mode), "Unsafe installation manifest.")
    record = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    require(isinstance(record, dict) and type(record.get("schema_version")) is int
            and record["schema_version"] == 1 and record.get("product") == "SoAI"
            and record.get("edition") == "soai-core" and record.get("target") == str(root),
            "This is not a verified SoAI Core installation at the recorded location.")


def verify_operations():
    for directory in (root / "data", root / "data/state", locks, root / "data/locks"):
        if present(directory):
            safe_directory(directory)
    for entry in root.iterdir():
        require(not entry.name.startswith((".soai_install_in_progress", ".soai_install_staging.",
                                           ".soai_install_previous.", ".soai_update_transaction_",
                                           ".soai_update_cleanup_",
                                           "restart_purge.sentinel.", "restart_purge.manifest.json"))
                or entry == purge, f"Finish pending recovery before uninstalling: {entry.name}")
    for path in (install_lock, locks / "soai.managed_runtime.lock.d",
                 root / "data/state/backup_restore_journal.json",
                 root / "data/locks/soai.update.lock.d", root / "restart_purge.sentinel"):
        require(not present(path), f"Finish the active SoAI operation first: {path.name}")


def service_state():
    installed = present(plist)
    if installed:
        metadata = plist.lstat()
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
                and not metadata.st_mode & 0o022, "Unsafe launch daemon file.")
        with plist.open("rb") as stream:
            properties = plistlib.load(stream)
        require(isinstance(properties, dict) and properties.get("Label") == label
                and properties.get("WorkingDirectory") == str(root)
                and properties.get("ProgramArguments") == [str(root / "soai.sh"), "start"],
                "The system launch daemon does not match this installation.")
    result = subprocess.run(["/bin/launchctl", "print", service], capture_output=True,
                            text=True, timeout=10)
    if result.returncode == 113:
        return installed, False
    require(result.returncode == 0 and installed, "Cannot verify the loaded SoAI service.")
    lines = {line.strip() for line in result.stdout.splitlines()}
    require(f"program = {root}/soai.sh" in lines and f"path = {plist}" in lines,
            "The loaded daemon does not match the installed SoAI service.")
    return True, True


def confirm(options):
    if options.dry_run or options.yes:
        return
    with open("/dev/tty", encoding="utf-8") as terminal:
        if not options.keep_data:
            print("1  Uninstall and keep data and plugins\n"
                  "2  Permanently remove SoAI and all local data\n"
                  "3  Preview full removal\n0  Cancel")
            print("Selection [0]: ", end="", flush=True)
            choice = terminal.readline().strip()
            require(choice in ("1", "2", "3"), "Uninstall cancelled.")
            options.keep_data = choice == "1"
            options.dry_run = choice == "3"
            if options.dry_run:
                return
        word = "REMOVE" if options.keep_data else "DELETE"
        print(f"Type {word} to confirm: ", end="", flush=True)
        require(terminal.readline().strip() == word, "Uninstall cancelled.")


def acquire(path, resources):
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    handle = resources.enter_context(os.fdopen(descriptor, "r+b", buffering=0))
    metadata = os.fstat(descriptor)
    require(stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1
            and (path != purge or metadata.st_size == 0), f"Unsafe lock: {path}")
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise
    require(os.path.samestat(metadata, path.lstat()), f"Lock changed: {path}")


def remove_directory(parent, name, device):
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        identity = os.fstat(descriptor)
        require(identity.st_dev == device, f"Refusing to cross a mounted volume: {name}")
        for child in os.listdir(descriptor):
            metadata = os.stat(child, dir_fd=descriptor, follow_symlinks=False)
            if stat.S_ISDIR(metadata.st_mode):
                remove_directory(descriptor, child, device)
            else:
                os.unlink(child, dir_fd=descriptor)
        require(os.path.samestat(identity, os.stat(name, dir_fd=parent, follow_symlinks=False)),
                f"Directory changed during removal: {name}")
        os.rmdir(name, dir_fd=parent)
    finally:
        os.close(descriptor)


def remove(path):
    if not present(path):
        return
    if stat.S_ISDIR(path.lstat().st_mode):
        safe_directory(path)
        remove_directory(None, path, root.stat().st_dev)
    else:
        path.unlink()
    require(not present(path), f"Could not remove {path}")


def uninstall(options):
    verify_installation()
    installed, loaded = service_state()
    print(f"SoAI Core — {root}\nExternal storage and unrelated files will be kept.", flush=True)
    confirm(options)
    targets = [root / name for name in managed]
    final_targets = [root / "soai_main_venv"]
    if not options.keep_data:
        targets.append(root / "plugins")
        final_targets = [root / "data", *final_targets, root / "VERSION", manifest]
    final_targets.append(script)
    if installed:
        print(f"Remove launch daemon: {plist}")
    for path in targets + final_targets:
        if present(path):
            print(f"Remove: {path}")
    if options.keep_data:
        print("Keeping data, plugins, VERSION and the installation manifest.")
    if options.dry_run:
        print("Preview complete. Nothing changed.")
        return
    if os.geteuid() and (installed or root.stat().st_uid == 0 or not os.access(root, os.W_OK)):
        require(pathlib.Path(sys.executable).resolve().is_relative_to(root / "soai_main_venv/bin"),
                "Repair the SoAI runtime before requesting administrator privileges.")
        for path in (script, *root.parents, root, root / "soai_main_venv",
                     root / "soai_main_venv/bin", pathlib.Path(sys.executable).resolve()):
            metadata = path.lstat()
            require(metadata.st_uid == 0 and not metadata.st_mode & 0o022
                    and not stat.S_ISLNK(metadata.st_mode), f"Unsafe elevation path: {path}")
        sys.stdout.flush()
        os.execv("/usr/bin/sudo", ["sudo", "--", "/bin/bash", str(script), "--yes",
                                  *(["--keep-data"] if options.keep_data else [])])
    verify_installation()
    verify_operations()
    require(service_state() == (installed, loaded), "Service changed. Retry uninstall.")
    with contextlib.ExitStack() as resources:
        instance.parent.mkdir(parents=True, exist_ok=True)
        acquire(instance.parent / "soai.installation.transaction.lock", resources)
        acquire(purge, resources)
        verify_operations()
        instance_locked = False
        if loaded:
            print("Stopping the SoAI launch daemon...", flush=True)
            subprocess.run(["/bin/launchctl", "bootout", service], check=True, timeout=90)
        elif present(instance):
            try:
                acquire(instance, resources)
            except BlockingIOError:
                require(stat.S_ISREG((root / "soai.sh").lstat().st_mode), "Unsafe SoAI launcher.")
                print("Stopping SoAI...", flush=True)
                subprocess.run([str(root / "soai.sh"), "stop"], check=True, timeout=120)
            else:
                instance_locked = True
        verify_installation()
        verify_operations()
        locks.mkdir(parents=True, exist_ok=True)
        install_lock.mkdir(mode=0o700)
        resources.callback(install_lock.rmdir)
        owner = install_lock / "pid"
        owner.write_text(str(os.getpid()) + "\n", encoding="ascii")
        resources.callback(owner.unlink)
        deadline = time.monotonic() + 60
        while not instance_locked:
            try:
                acquire(instance, resources)
                break
            except BlockingIOError:
                require(time.monotonic() < deadline, "SoAI is still running. Retry after shutdown.")
                time.sleep(0.5)
        require(not present(locks / "soai.runtime.lock.d")
                and not present(locks / "soai.managed_runtime.lock.d")
                and not present(root / "data/locks/soai.update.lock.d")
                and not present(root / "data/soai_process.dirty"),
                "SoAI shutdown is incomplete. Recover SoAI before uninstalling.")
        while service_state() != (installed, False):
            require(loaded and time.monotonic() < deadline, "Service did not unload.")
            time.sleep(0.5)
        if installed:
            plist.unlink()
        for path in targets:
            remove(path)
        purge.unlink()
    for path in final_targets:
        remove(path)
    if not any(root.iterdir()) and os.access(root.parent, os.W_OK):
        root.rmdir()
    else:
        print(f"Retained directory: {root}")
    print("SoAI was uninstalled successfully.")


parser = argparse.ArgumentParser(prog=script.name, allow_abbrev=False)
parser.add_argument("--dry-run", action="store_true", help="preview without making changes")
parser.add_argument("--keep-data", action="store_true", help="retain data and plugins")
parser.add_argument("--yes", action="store_true", help="skip confirmation, deleting data unless --keep-data is set")
try:
    uninstall(parser.parse_args(sys.argv[2:]))
except (OSError, ValueError, plistlib.InvalidFileException, subprocess.SubprocessError) as error:
    sys.exit(f"Uninstall incomplete: {error}. Check the installation and retry.")
PYTHON
