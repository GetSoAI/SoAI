// SoAI private WSL distribution registration and retirement [WslDistribution.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace SoAILauncher
{
    internal sealed class WslDistribution
    {
        internal const int ArchiveRequired = 1612;
        internal const string Provision = "--soai-wsl-provision";
        internal const string InspectImport = "inspect-import";
        internal const string BootstrapCommand = "--soai-wsl-bootstrap";
        internal const int BootstrapSeconds = 36000;

        internal const string Idle = "--soai-wsl-idle";
        internal const string Retire = "--soai-wsl-retire";
        internal const string RemoveService = "--soai-wsl-remove-service";
        internal readonly string Plugin;
        internal readonly string WorkloadUser;
        internal readonly string WorkloadHome;
        private readonly string package;
        private readonly string root;
        private readonly string storage;
        private readonly string location;
        private readonly string name;
        private readonly string journal;
        private readonly string receipt;

        internal WslDistribution(LauncherPaths paths, string plugin)
        {
            if (!ValidGuestPlugin(plugin)) { throw new ArgumentException("Invalid guest plugin."); }
            Plugin = plugin;
            WorkloadUser = "soai-" + plugin;
            WorkloadHome = "/var/lib/soai-" + plugin;
            package = Path.Combine(paths.RootDirectory, "plugins", plugin + ".soaiplugin");
            root = Path.Combine(paths.RootDirectory, "data", "wsl-" + plugin);
            storage = Path.Combine(root, "runtime");
            location = Path.Combine(storage, "distribution");
            journal = Path.Combine(storage, "ownership");
            receipt = Path.Combine(root, "windows-guest.json");
            name = "SoAI-" + plugin + "-" + LauncherPaths.StableRootIdentity(paths.RootDirectory);
        }

        internal static bool ValidGuestPlugin(string plugin)
        {
            return plugin != null && Regex.IsMatch(plugin, @"\A[a-z][a-z0-9_]{0,26}\z");
        }

        internal static string GuestName(LauncherPaths paths, string plugin)
        {
            if (!ValidGuestPlugin(plugin)) { throw new ArgumentException("Invalid guest plugin."); }
            return "SoAI-WSL-" + plugin + "-" + LauncherPaths.StableRootIdentity(paths.RootDirectory);
        }

        internal static string GuestAccount(LauncherPaths paths, string plugin)
        {
            return @"NT SERVICE\" + GuestName(paths, plugin);
        }

        internal static SortedSet<string> GuestPlugins(LauncherPaths paths)
        {
            var plugins = new SortedSet<string>(StringComparer.Ordinal);
            string suffix = "-" + LauncherPaths.StableRootIdentity(paths.RootDirectory);
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey services = machine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services"))
            {
                foreach (string name in services == null ? new string[0] : services.GetSubKeyNames())
                {
                    if (name.StartsWith("SoAI-WSL-", StringComparison.Ordinal) && name.EndsWith(suffix, StringComparison.Ordinal))
                    {
                        plugins.Add(name.Substring(9, name.Length - 9 - suffix.Length));
                    }
                }
            }
            foreach (string[] location in new string[][] { new string[] { "data", "wsl-", "" }, new string[] { @"data\state", "wsl-", "-profile-retirement" } })
            {
                string directory = Path.Combine(paths.RootDirectory, location[0]);
                if (!Directory.Exists(directory)) { continue; }
                foreach (string entry in Directory.GetFileSystemEntries(directory, location[1] + "*" + location[2]))
                {
                    string name = Path.GetFileName(entry);
                    plugins.Add(name.Substring(location[1].Length, name.Length - location[1].Length - location[2].Length));
                }
            }
            plugins.RemoveWhere(plugin => !ValidGuestPlugin(plugin));
            return plugins;
        }

        internal static string ApprovedDigest(LauncherPaths paths, string key = "rootfs_sha256")
        {
            string filename = Path.Combine(paths.BackendDirectory, "plugins", "manager", "windows_guest.json");
            InitialUserProvisioningCommand.RequireTrustedAncestors(filename);
            Dictionary<string, object> manifest = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(
                File.ReadAllText(filename, Encoding.UTF8));
            object digest;
            if (!manifest.TryGetValue(key, out digest) || !ValidDigest(digest as string))
            {
                throw new InvalidDataException("A verified WSL artifact is required for this installation.");
            }
            return (string)digest;
        }

        internal static string Digest(Stream input)
        {
            using (SHA256 algorithm = SHA256.Create())
            {
                return BitConverter.ToString(algorithm.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
            }
        }

        internal static bool ValidDigest(string value)
        {
            return value != null && Regex.IsMatch(value, @"\A[a-f0-9]{64}\z");
        }

        internal string InstallerPath()
        {
            InitialUserProvisioningCommand.RequireTrustedAncestors(root);
            if (!InitialUserProvisioningCommand.Exists(root))
            {
                NativeFilesystemHandles.CreateProtectedDirectory(root, "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)");
            }
            RequireEntry(root, true);
            string installer = Path.Combine(root, "wsl.msi");
            if (InitialUserProvisioningCommand.Exists(installer)) { RequireEntry(installer, false); }
            return installer;
        }

        internal void PrepareStorage(string account, bool allowCreation)
        {
            InitialUserProvisioningCommand.RequireTrustedAncestors(root);
            string serviceSid = new NTAccount(account).Translate(typeof(SecurityIdentifier)).Value;
            string security = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;" + serviceSid + ")";
            if (!InitialUserProvisioningCommand.Exists(root) && allowCreation) { NativeFilesystemHandles.CreateProtectedDirectory(root, security); }
            RequireEntry(root, true);
            string runtimeSecurity = InstallationSecurity.GuestRuntimeSecurity(serviceSid);
            if (!InitialUserProvisioningCommand.Exists(storage) && allowCreation)
            {
                NativeFilesystemHandles.CreateProtectedDirectory(storage, runtimeSecurity);
            }
            List<SafeFileHandle> retained = NativeFilesystemHandles.RetainDirectoryAncestors(storage);
            try
            {
                InstallationSecurity.EnsureGuestRuntimeAccess(storage, serviceSid);
                InstallationSecurity.Protect(root, security);
            }
            finally
            {
                foreach (SafeFileHandle handle in retained) { handle.Dispose(); }
            }
        }

        internal bool NeedsArchive(string digest)
        {
            if (InitialUserProvisioningCommand.Exists(Path.Combine(root, "rootfs.tar"))) { return false; }
            if (!InitialUserProvisioningCommand.Exists(journal)) { return true; }
            string[] fields = ReadRecord(journal);
            return fields[0] == "importing" && fields[2] == digest;
        }

        internal static void RequireVacantImport(string registration, bool locationExists)
        {
            if (registration != null || locationExists)
            {
                throw new InvalidDataException("Cannot manage an unowned or incompletely imported WSL installation.");
            }
        }

        private string[] ReconcileRecord(string digest)
        {
            RequireEntry(storage, true);
            string[] fields = PublishRecord();
            if (fields != null && digest != null && fields[2] != digest)
            {
                throw new InvalidOperationException("The WSL filesystem identity changed.");
            }
            return fields;
        }

        internal void InspectDestination(string digest)
        {
            string[] fields = ReconcileRecord(digest);
            if (fields != null && fields[0] != "importing") { throw new InvalidDataException("Unexpected WSL import state."); }
            RequireVacantImport(Registration(), InitialUserProvisioningCommand.Exists(location));
        }

        private string[] ReadRecord(string path)
        {
            RequireEntry(storage, true);
            RequireEntry(path, false);
            if (new FileInfo(path).Length > 512) { throw new InvalidDataException("Oversized WSL ownership record."); }
            return ParseRecord(File.ReadAllText(path, Encoding.ASCII), name);
        }

        internal static bool MatchesLocation(string expected, string registered)
        {
            if (string.IsNullOrEmpty(registered)) { return false; }
            string logical = LauncherPaths.RemoveWindowsPathNamespace(registered).TrimEnd('\\');
            return string.Equals(expected, logical, StringComparison.OrdinalIgnoreCase);
        }

        private string Registration()
        {
            string match = null;
            using (RegistryKey catalog = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Lxss"))
            {
                if (catalog == null) { return null; }
                foreach (string key in catalog.GetSubKeyNames())
                {
                    using (RegistryKey entry = catalog.OpenSubKey(key))
                    {
                        if (entry == null) { throw new InvalidOperationException("WSL inventory changed."); }
                        string registered = entry.GetValue("DistributionName") as string;
                        string directory = entry.GetValue("BasePath", null, RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
                        bool sameName = string.Equals(name, registered, StringComparison.OrdinalIgnoreCase);
                        bool sameLocation = MatchesLocation(location, directory);
                        if (!sameName && !sameLocation) { continue; }
                        Guid identifier;
                        if (!sameName || !sameLocation || match != null || !Guid.TryParseExact(key, "B", out identifier)
                            || identifier == Guid.Empty || !object.Equals(entry.GetValue("Version"), 2)
                            || !WslPlatform.IsInstalledGuest(entry))
                        {
                            throw new InvalidOperationException("WSL distribution ownership mismatch.");
                        }
                        match = identifier.ToString("N");
                    }
                }
            }
            return match;
        }

        internal static string RequireEntry(string path, bool directory)
        {
            using (SafeFileHandle handle = NativeFilesystemHandles.CreateFile(
                LauncherPaths.ToNativeFilesystemPath(path), 0x80, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero))
            {
                NativeFilesystemHandles.FileHandleInformation information;
                if (handle.IsInvalid || !NativeFilesystemHandles.GetFileInformationByHandle(handle, out information))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                }
                if ((information.Attributes & 0x410) != (directory ? 0x10 : 0) || (!directory && information.Links != 1))
                {
                    throw new InvalidOperationException("Unsafe WSL storage entry.");
                }
                return string.Format(CultureInfo.InvariantCulture, "{0:x8}{1:x8}{2:x8}",
                    information.VolumeSerial, information.IndexHigh, information.IndexLow);
            }
        }

        private string Binding()
        {
            string registration = Registration();
            if (registration == null) { throw new InvalidOperationException("Missing WSL registration."); }
            return registration + ":" + RequireEntry(location, true) + ":" + RequireEntry(Path.Combine(location, WslPlatform.GuestDisk), false);
        }

        private string[] PublishRecord(string record = null)
        {
            string pending = journal + ".pending";
            if (record != null) { NativeFilesystemHandles.WriteNewDurableFile(pending, record); }
            string[] current = InitialUserProvisioningCommand.Exists(journal) ? ReadRecord(journal) : null;
            if (!InitialUserProvisioningCommand.Exists(pending) && record == null) { return current; }
            string[] next = ReadRecord(pending);
            RequireTransition(current, next);
            if (current == null) { File.Move(pending, journal); }
            else { File.Replace(pending, journal, null); }
            return next;
        }

        internal static void RequireTransition(string[] current, string[] next)
        {
            if (current == null && next[0] == "importing") { return; }
            if (current != null && current[1] == next[1] && current[2] == next[2])
            {
                if (current[0] == "importing" && next[0] == "importing") { return; }
                if (current[3] == next[3] && (current[0] == "importing" && next[0] == "marking"
                    || current[4] == next[4] && (current[0] == "marking" && next[0] == "owned"
                        || (current[0] == "owned" || current[0] == "retiring") && next[0] == "retiring"))) { return; }
            }
            throw new InvalidDataException("Unexpected pending WSL ownership transition.");
        }

        internal static string[] ParseRecord(string record, string expectedName)
        {
            string[] fields = record.Split('|');
            if (fields.Length != 5 || fields[1] != expectedName
                || !ValidDigest(fields[2])
                || !Regex.IsMatch(fields[3], @"\A[a-f0-9]{32}\z")
                || (fields[0] == "importing" ? fields[4] != ""
                    : ((fields[0] != "marking" && fields[0] != "owned" && fields[0] != "retiring")
                        || !Regex.IsMatch(fields[4], @"\A[a-f0-9]{32}:[a-f0-9]{24}:[a-f0-9]{24}\z"))))
            {
                throw new InvalidDataException("Invalid guest ownership record.");
            }
            return fields;
        }

        private void Import(string digest)
        {
            string archive = Path.Combine(root, "rootfs.tar");
            RequireEntry(archive, false);
            using (FileStream input = new FileStream(archive, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (Digest(input) != digest) { throw new InvalidDataException("WSL filesystem integrity check failed."); }
                RequireVacantImport(Registration(), InitialUserProvisioningCommand.Exists(location));
                string identity = name + "|" + digest + "|" + Guid.NewGuid().ToString("N") + "|";
                PublishRecord("importing|" + identity);
                Execute(900000, "--import", name, location, archive, "--version", "2");
                CompleteMarker(PublishRecord("marking|" + identity + Binding()));
            }
        }

        internal bool HasRuntimeStorage()
        {
            if (!InitialUserProvisioningCommand.Exists(root)) { return false; }
            InitialUserProvisioningCommand.RequireTrustedAncestors(root);
            RequireEntry(root, true);
            if (!InitialUserProvisioningCommand.Exists(storage)) { return false; }
            RequireEntry(storage, true);
            return true;
        }

        private bool HasRuntimeContent()
        {
            return HasRuntimeStorage() && Directory.GetFileSystemEntries(storage).Length != 0;
        }

        internal bool HasRetirementWork()
        {
            return HasRuntimeContent() || InitialUserProvisioningCommand.Exists(receipt);
        }

        internal void RequireReleasedStorage()
        {
            if (HasRuntimeContent())
            {
                throw new InvalidOperationException("Retire the WSL distribution before deleting its service.");
            }
        }

        internal static string RequireInstallationReceipt(string content, string expectedName, string requested)
        {
            Dictionary<string, object> record = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(content);
            object distribution;
            object ownership;
            object catalog;
            if (record == null || !record.TryGetValue("distribution", out distribution) || !object.Equals(distribution, expectedName)
                || !record.TryGetValue("ownership", out ownership) || !ValidDigest(ownership as string)
                || !record.TryGetValue("catalog", out catalog) || !ValidDigest(catalog as string)
                || (requested != null && !requested.Equals(catalog)))
            {
                throw new InvalidDataException("The private guest receipt belongs to a different or incomplete installation.");
            }
            return (string)ownership;
        }

        internal string VerifyReceipt(string requested = null, WslModelAccess access = null)
        {
            if (requested == null && !InitialUserProvisioningCommand.Exists(receipt)) { return null; }
            InitialUserProvisioningCommand.RequireTrustedAncestors(receipt);
            RequireEntry(receipt, false);
            if (access != null) { access.RetainReceipt(receipt); }
            if (new FileInfo(receipt).Length > 65536) { throw new InvalidDataException("Oversized WSL installation receipt."); }
            return RequireInstallationReceipt(File.ReadAllText(receipt, Encoding.UTF8), name, requested);
        }

        internal void FinishRetirement()
        {
            RequireReleasedStorage();
            if (!InitialUserProvisioningCommand.Exists(receipt)) { return; }
            string identity = RequireEntry(receipt, false);
            VerifyReceipt();
            if (RequireEntry(receipt, false) != identity) { throw new InvalidDataException("The WSL receipt changed during removal."); }
            File.Delete(receipt);
            if (InitialUserProvisioningCommand.Exists(receipt)) { throw new InvalidOperationException("The WSL installation receipt was not removed."); }
        }

        private void CompleteMarker(string[] fields)
        {
            if (fields[4] != Binding()) { throw new InvalidOperationException("Imported WSL disk identity changed."); }
            Execute(60000, "--distribution", name, "--user", "root", "--exec", "/usr/bin/touch", "/etc/soai-" + fields[3]);
            Verify(fields[4], fields[3]);
            fields[0] = "owned";
            PublishRecord(string.Join("|", fields));
        }

        private void Verify(string binding, string marker)
        {
            if (binding != Binding()) { throw new InvalidOperationException("WSL disk identity changed."); }
            Execute(60000, "--distribution", name, "--user", "root", "--exec", "/usr/bin/test", "-f", "/etc/soai-" + marker);
            if (binding != Binding()) { throw new InvalidOperationException("WSL registration changed."); }
        }

        internal const string EnsureAccount = @"import grp, os, pwd, stat, subprocess, sys
user, home, marker = sys.argv[1:]
if os.geteuid() != 0 or os.path.realpath(home) != home:
    raise PermissionError('Invalid workload account provisioning context')
try:
    account = pwd.getpwnam(user)
except KeyError:
    if os.path.lexists(home):
        raise FileExistsError('Workload home already exists')
    subprocess.run(['/usr/sbin/useradd', '--system', '--user-group', '--no-create-home',
                    '--home-dir', home, '--shell', '/usr/sbin/nologin', '--comment', marker,
                    '--no-log-init', user], check=True, timeout=30,
                   env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
    account = pwd.getpwnam(user)
uid, gid = account.pw_uid, account.pw_gid
if (not uid or not gid or account.pw_gecos != marker or account.pw_dir != home
        or account.pw_shell != '/usr/sbin/nologin' or pwd.getpwuid(uid) != account
        or grp.getgrgid(gid).gr_name != user or set(os.getgrouplist(user, gid)) != {gid}):
    raise PermissionError('Unexpected workload identity')
if not os.path.lexists(home):
    staging = home + '.' + marker
    os.makedirs(staging, mode=0o700, exist_ok=True)
    entry = os.lstat(staging)
    if (not stat.S_ISDIR(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o700
            or (entry.st_uid, entry.st_gid) not in {(0, 0), (uid, gid)} or os.listdir(staging)):
        raise PermissionError('Unexpected workload staging directory')
    os.chown(staging, uid, gid, follow_symlinks=False)
    os.rename(staging, home)
entry = os.lstat(home)
if (not stat.S_ISDIR(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o700
        or (entry.st_uid, entry.st_gid) != (uid, gid)):
    raise PermissionError('Unexpected workload storage identity')";
        internal const string VerifyIdle = @"import os, pwd, sys, tempfile
user, home, marker = sys.argv[1:]
account = pwd.getpwnam(user)
if (not os.getuid() or not os.getgid() or account.pw_gecos != marker or account.pw_dir != home
        or os.getresuid() != (account.pw_uid,) * 3 or os.getresgid() != (account.pw_gid,) * 3
        or set(os.getgroups()) - {account.pw_gid}):
    raise PermissionError('Unexpected workload execution identity')
os.chdir(home)
with tempfile.TemporaryFile(dir=home) as probe:
    probe.write(b'soai')
    probe.flush()
with os.scandir('/proc') as processes:
    for process in processes:
        if not process.name.isdecimal() or int(process.name) == os.getpid():
            continue
        try:
            with open(process.path + '/status', 'rb') as status:
                owners = next(line for line in status if line.startswith(b'Uid:')).split()[1:]
        except FileNotFoundError:
            continue
        if str(account.pw_uid).encode('ascii') in owners:
            raise RuntimeError('Guest workload is still running')";

        internal void RequireIdle()
        {
            string[] fields = ReadRecord(journal);
            if (fields[0] != "owned") { throw new InvalidOperationException("The private distribution is not ready."); }
            Verify(fields[4], fields[3]);
            Execute(60000, WorkloadArguments(fields[3], VerifyIdle));
            if (fields[4] != Binding()) { throw new InvalidOperationException("Guest registration changed during verification."); }
        }

        internal string[] WorkloadArguments(string marker, string program, string directory = null, params string[] arguments)
        {
            if (!Regex.IsMatch(marker, @"\A[a-f0-9]{32}\z")) { throw new InvalidDataException("Invalid guest identity."); }
            List<string> command = new List<string>();
            if (directory != null) { command.AddRange(new string[] { "--cd", directory }); }
            command.AddRange(new string[] { "--distribution", name, "--user", "root", "--exec" });
            if (program != EnsureAccount)
            {
                command.AddRange(new string[] { "/usr/bin/setpriv", "--reuid=" + WorkloadUser,
                    "--regid=" + WorkloadUser, "--clear-groups", "--no-new-privs", "--reset-env" });
            }
            command.AddRange(new string[] { "/usr/bin/python3", "-I", "-S", "-c", program, WorkloadUser, WorkloadHome, marker });
            command.AddRange(arguments);
            return command.ToArray();
        }

        internal FileStream OpenPackage(out string digest)
        {
            InitialUserProvisioningCommand.RequireTrustedAncestors(package);
            RequireEntry(package, false);
            FileStream archive = File.Open(LauncherPaths.ToNativeFilesystemPath(package), FileMode.Open, FileAccess.Read, FileShare.Read);
            try
            {
                digest = Digest(archive);
                return archive;
            }
            catch
            {
                archive.Dispose();
                throw;
            }
        }

        private const string RunPackage = @"import os, sys
source = os.getcwd()
archive, expected, operation, *arguments = sys.argv[4:]
del sys.argv[4:]
" + VerifyIdle + @"
import hashlib, subprocess
path = subprocess.check_output(['wslpath', '-a', '-u', archive], stdin=subprocess.DEVNULL, timeout=10).decode('utf-8').removesuffix('\n')
if not os.path.isabs(path) or ':' in path or '\n' in path:
    raise ValueError('Invalid workload location')
with open(path, 'rb') as program:
    if hashlib.file_digest(program, 'sha256').hexdigest() != expected:
        raise ValueError('Guest workload identity changed')
if operation != 'serve':
    os.chdir(source)
environment = {'HOME': home, 'LC_ALL': 'C.UTF-8', 'PATH': os.environ['PATH'], 'PYTHONPATH': path}
os.execve(sys.executable, [sys.executable, '-P', '-s', '-S', '-m', 'guest', operation, home, marker, *arguments], environment)";

        internal string[] BootstrapArguments(string marker, string catalogDigest, string packageDigest)
        {
            if (!ValidDigest(catalogDigest) || !ValidDigest(packageDigest))
            {
                throw new InvalidDataException("Invalid bootstrap digest.");
            }
            return WorkloadArguments(marker, RunPackage, root, package, packageDigest, "bootstrap", catalogDigest);
        }

        internal void Bootstrap(string filesystemDigest)
        {
            string[] fields = ReadRecord(journal);
            if (fields[0] != "owned" || fields[2] != filesystemDigest)
            {
                throw new InvalidOperationException("The private distribution is not ready.");
            }
            Verify(fields[4], fields[3]);
            string catalog = Path.Combine(root, "dependencies.json");
            RequireEntry(catalog, false);
            string packageDigest;
            using (FileStream program = OpenPackage(out packageDigest))
            using (FileStream dependencies = File.Open(catalog, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (dependencies.Length > 1048576) { throw new InvalidDataException("Oversized dependency catalog."); }
                string[] arguments = BootstrapArguments(fields[3], Digest(dependencies), packageDigest);
                WslPlatform.RunBootstrap(StartInfo(arguments), BootstrapSeconds, root, delegate
                {
                    if (Binding() != fields[4]) { throw new InvalidOperationException("Guest registration changed before cancellation."); }
                    Execute(60000, "--terminate", name);
                });
            }
            if (fields[4] != Binding()) { throw new InvalidOperationException("Guest registration changed during bootstrap."); }
        }

        internal void Reconcile(bool retire, string digest)
        {
            ReconcileDistribution(retire, digest);
            if (retire) { return; }
            string[] fields = ReadRecord(journal);
            if (fields[0] != "owned" || fields[2] != digest || fields[4] != Binding())
            {
                throw new InvalidOperationException("Guest registration changed before workload preparation.");
            }
            Execute(60000, WorkloadArguments(fields[3], EnsureAccount));
            Execute(60000, WorkloadArguments(fields[3], VerifyIdle));
            if (fields[4] != Binding()) { throw new InvalidOperationException("Guest registration changed during preparation."); }
        }

        private void ReconcileDistribution(bool retire, string digest)
        {
            string[] fields = ReconcileRecord(digest);
            if (fields == null || fields[0] == "importing")
            {
                RequireVacantImport(Registration(), InitialUserProvisioningCommand.Exists(location));
                if (!retire) { Import(digest); }
                else if (fields != null) { File.Delete(journal); }
                return;
            }
            if (!retire && fields[0] == "retiring")
            {
                throw new InvalidOperationException("WSL installation is pending retirement.");
            }
            if (fields[0] != "retiring" || Registration() != null)
            {
                bool marking = fields[0] == "marking";
                if (marking) { CompleteMarker(fields); }
                if (retire || !marking) { Verify(fields[4], fields[3]); }
                if (!retire) { return; }
                fields[0] = "retiring";
                PublishRecord(string.Join("|", fields));
                Execute(60000, "--terminate", name);
                if (Binding() != fields[4]) { throw new InvalidOperationException("WSL ownership changed before removal."); }
                Execute(180000, "--unregister", name);
            }
            if (Registration() != null)
            {
                throw new InvalidOperationException("WSL retirement did not release all resources.");
            }
            if (InitialUserProvisioningCommand.Exists(location))
            {
                if (!fields[4].Split(':')[1].Equals(RequireEntry(location, true), StringComparison.Ordinal))
                {
                    throw new InvalidOperationException("WSL storage location changed.");
                }
                Directory.Delete(location);
            }
            File.Delete(journal);
        }

        internal static void CheckAvailability()
        {
            Execute(45000, "--list", "--quiet");
        }

        internal static void RequireLaunchOwnership(string[] fields, string filesystem, string catalog, string ownership)
        {
            using (MemoryStream record = new MemoryStream(Encoding.ASCII.GetBytes(string.Join("|", fields))))
            {
                if (fields[0] != "owned" || fields[2] != filesystem || !ValidDigest(catalog)
                    || Digest(record) != ownership)
                {
                    throw new InvalidDataException("A matching guest receipt is required.");
                }
            }
        }

        internal ProcessStartInfo InferenceStart(string filesystem, string catalog, string port, string model, string ownership, string packageDigest)
        {
            string[] fields = ReadRecord(journal);
            RequireLaunchOwnership(fields, filesystem, catalog, ownership);
            Verify(fields[4], fields[3]);
            RequireEntry(model, WslModelAccess.ModelDirectory(model) == model);
            return StartInfo(InferenceArguments(fields[3], catalog, port, model, packageDigest));
        }

        internal string[] InferenceArguments(string marker, string catalog, string port, string model, string packageDigest)
        {
            string directory = WslModelAccess.ModelDirectory(model);
            if (!ValidDigest(packageDigest)) { throw new InvalidDataException("Invalid guest package."); }
            List<string> arguments = new List<string> { package, packageDigest, "serve", directory, catalog, port };
            if (directory != model) { arguments.Add(Path.GetFileName(model)); }
            return WorkloadArguments(marker, RunPackage, null, arguments.ToArray());
        }

        internal static ProcessStartInfo StartInfo(string[] arguments)
        {
            ProcessStartInfo start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "wsl.exe"),
                string.Join(" ", Array.ConvertAll(arguments, WslPlatform.QuoteArgument)));
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.WorkingDirectory = Environment.SystemDirectory;
            return start;
        }

        private static void Execute(int timeout, params string[] arguments)
        {
            using (Process process = Process.Start(StartInfo(arguments)))
            {
                if (!process.WaitForExit(timeout))
                {
                    process.Kill();
                    if (!process.WaitForExit(10000)) { throw new TimeoutException("WSL client did not stop."); }
                    throw new TimeoutException("WSL operation expired.");
                }
                if (process.ExitCode != 0) { throw new Win32Exception(process.ExitCode); }
            }
        }
    }
}
