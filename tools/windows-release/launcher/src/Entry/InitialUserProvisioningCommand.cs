// SoAI Windows launcher InitialUserProvisioningCommand [InitialUserProvisioningCommand.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Threading;

namespace SoAILauncher
{
    internal static class InitialUserProvisioningCommand
    {
        private sealed class ProvisioningOutcomeException : Exception
        {
            public int ExitCode { get; private set; }
            public ProvisioningOutcomeException(int childExit, Exception cause)
                : base(childExit == 0 || childExit == 4
                    ? "The initial administrator exists, but native ownership cleanup failed. Do not provision again; preserve the reservation evidence and use repair."
                    : childExit == 5
                    ? "Account outcome is unresolved. Preserve the database and reservation evidence; use repair before retrying."
                    : "Native provisioning cleanup failed. Preserve the reported account outcome and reservation evidence; use repair before retrying.", cause)
            { ExitCode = childExit == 0 || childExit == 4 ? 4 : childExit == 5 ? 5 : 1; }
        }
        private const string Provision = "--provision-initial-user";
        private const string PasswordStdin = "--password-stdin";
        private const string Usage = "Use --provision-initial-user USERNAME [--password-stdin] [--verbose] without other actions or operands.";

        public static string Classify(string[] arguments)
        {
            bool candidate = false;
            bool help = false;
            bool version = false;
            bool expectsValue = false;
            foreach (string token in arguments)
            {
                if (expectsValue)
                {
                    expectsValue = false;
                    if (!token.StartsWith("-", StringComparison.Ordinal)) { continue; }
                }
                if (token == "--") { break; }
                if (token == "help" || token == "--help" || token == "-h") { help = true; }
                if (token == "version" || token == "--version" || token == "-version") { version = true; }
                string option = token.Split('=')[0];
                if (option == "provision-initial-user" || option == "password-stdin"
                    || option.StartsWith(Provision, StringComparison.Ordinal) || option.StartsWith(PasswordStdin, StringComparison.Ordinal)
                    || (option.StartsWith("--", StringComparison.Ordinal) && option.Length > 2
                        && (Provision.StartsWith(option, StringComparison.Ordinal) || PasswordStdin.StartsWith(option, StringComparison.Ordinal)))) { candidate = true; }
                expectsValue = token == Provision || token == "provision-initial-user"
                    || token == "--reset-user-password" || token == "-reset-user-password" || token == "reset-user-password";
            }
            if (!candidate) { return "none"; }
            if (help) { return "help"; }
            if (version) { return "version"; }
            bool usernameSeen = false;
            bool stdinSeen = false;
            for (int index = 0; index < arguments.Length; index++)
            {
                string token = arguments[index];
                if (token.StartsWith(Provision + "=", StringComparison.Ordinal) || token.StartsWith("provision-initial-user=", StringComparison.Ordinal))
                {
                    if (usernameSeen || token.Substring(token.IndexOf('=') + 1).Length == 0) { return "invalid"; }
                    usernameSeen = true;
                }
                else if (token == Provision || token == "provision-initial-user")
                {
                    if (usernameSeen || index + 1 >= arguments.Length || arguments[index + 1].Length == 0 || arguments[index + 1].StartsWith("-", StringComparison.Ordinal)) { return "invalid"; }
                    usernameSeen = true;
                    index++;
                }
                else if (token == PasswordStdin || token == "password-stdin")
                {
                    if (stdinSeen) { return "invalid"; }
                    stdinSeen = true;
                }
                else if (token != "--verbose" && token != "-verbose" && token != "verbose") { return "invalid"; }
            }
            return usernameSeen ? "provision" : "invalid";
        }

        public static int Run(string[] arguments, string action)
        {
            try
            {
                NativeConsole.AttachPreservingRedirectedStreams();
                NativeConsole.UseStrictUtf8StandardStreams();
                if (action == "help")
                {
                    Console.WriteLine(Usage);
                    Console.WriteLine("Create the initial administrator offline while SoAI is stopped. Complete required licensing in Settings afterward. Organizational evaluations use the browser wizard.");
                    return 0;
                }
                if (action == "invalid") { return ReportFailure("Invalid offline provisioning invocation. " + Usage, 2); }
                AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
                AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
                LauncherPaths paths = LauncherPaths.FromExecutable();
                if (action == "version")
                {
                    string version = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(paths.RootDirectory, "VERSION"))).Trim();
                    if (!ReleaseVersionText.IsValid(version)) { throw new InvalidOperationException("Installed version identity is invalid. Repair SoAI before retrying."); }
                    Console.WriteLine("SoAI " + version);
                    return 0;
                }
                if (!PrivilegeState.IsElevated()) { return ReportFailure("Use the installed launcher from an administrator terminal. Redirected password input is not elevated automatically.", 1); }
                return RunReserved(paths, arguments);
            }
            catch (ProvisioningOutcomeException exception) { return ReportFailure(exception.Message, exception.ExitCode); }
            catch (NativeFilesystemHandles.InstallerGateBusyException exception) { return ReportFailure(exception.Message, 3); }
            catch (UnauthorizedAccessException) { return WriteFilesystemFailure(5); }
            catch (IOException exception) { return WriteFilesystemFailure(exception.HResult & 0xFFFF); }
            catch (Win32Exception exception) { return WriteFilesystemFailure(exception.NativeErrorCode); }
            catch (InvalidOperationException exception)
            {
                return ReportFailure("Offline provisioning could not complete: " + exception.Message, 1);
            }
            catch (Exception)
            {
                return ReportFailure("Offline provisioning could not complete safely. Preserve the installation and use repair before retrying.", 1);
            }
        }

        internal static int ReportFailure(string message, int exitCode)
        {
            try { Console.Error.WriteLine(message); }
            catch (IOException) { return exitCode; }
            catch (ObjectDisposedException) { return exitCode; }
            return exitCode;
        }

        internal static int WriteFilesystemFailure(int error)
        {
            if (error == 32 || error == 33) { return ReportFailure("Installation admission is busy. Wait for the owning operation and retry.", 3); }
            if (error == 5) { return ReportFailure("Provisioning access was denied. Use the installation owner's administrator terminal and verify filesystem permissions.", 1); }
            if (error == 39 || error == 112) { return ReportFailure("There is not enough free disk space. Free space and use repair before retrying.", 1); }
            if (error == 2 || error == 3) { return ReportFailure("A required installed file is missing. Repair the installed edition before retrying.", 1); }
            return ReportFailure("Provisioning storage could not be accessed. Check available space and permissions, then use repair before retrying.", 1);
        }

        internal static bool Exists(string path)
        {
            uint attributes = NativeFilesystemHandles.GetFileAttributes(LauncherPaths.ToNativeFilesystemPath(path));
            if (attributes != uint.MaxValue) { return true; }
            int error = Marshal.GetLastWin32Error();
            if (error == 2 || error == 3) { return false; }
            throw new Win32Exception(error, "Provisioning storage cannot be inspected safely.");
        }

        internal static void RequireTrustedAncestors(string path)
        {
            string absolute = Path.GetFullPath(path);
            DriveType drive = new DriveInfo(Path.GetPathRoot(absolute)).DriveType;
            if (drive != DriveType.Fixed && drive != DriveType.Removable && drive != DriveType.Ram)
            { throw new InvalidOperationException("Offline provisioning requires verifiable local storage."); }
            HashSet<string> trusted = new HashSet<string>(StringComparer.Ordinal)
            {
                "S-1-5-18", "S-1-5-32-544", WindowsIdentity.GetCurrent().User.Value,
                "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
            };
            string current = absolute;
            bool nearest = true;
            while (current != null)
            {
                if (Exists(current))
                {
                    string native = LauncherPaths.ToNativeFilesystemPath(current);
                    FileAttributes attributes = File.GetAttributes(native);
                    if ((attributes & FileAttributes.ReparsePoint) != 0) { throw new InvalidOperationException("Provisioning paths cannot contain links or reparse points."); }
                    bool directory = (attributes & FileAttributes.Directory) != 0;
                    FileSystemSecurity security = directory ? (FileSystemSecurity)Directory.GetAccessControl(native) : File.GetAccessControl(native);
                    RawSecurityDescriptor descriptor = new RawSecurityDescriptor(security.GetSecurityDescriptorBinaryForm(), 0);
                    if (descriptor.Owner == null || !trusted.Contains(descriptor.Owner.Value) || descriptor.DiscretionaryAcl == null)
                    { throw new InvalidOperationException("Provisioning storage is not owned and protected by a trusted principal."); }
                    bool ancestor = !nearest && current != absolute && current != Path.GetDirectoryName(absolute);
                    bool volumeRoot = ancestor && String.Equals(current, Path.GetPathRoot(absolute), StringComparison.OrdinalIgnoreCase);
                    uint writeMask = volumeRoot ? 0x500C0040U : ancestor ? 0x500D0040U : 0x500D0156U;
                    foreach (GenericAce entry in descriptor.DiscretionaryAcl)
                    {
                        if ((entry.AceFlags & AceFlags.InheritOnly) != 0) { continue; }
                        CommonAce rule = entry as CommonAce;
                        if (rule == null || rule.IsCallback) { throw new InvalidOperationException("Provisioning storage access controls cannot be verified."); }
                        if (rule.AceQualifier == AceQualifier.AccessDenied) { continue; }
                        if (rule.AceQualifier != AceQualifier.AccessAllowed || (unchecked((uint)rule.AccessMask) & writeMask) != 0 && !trusted.Contains(rule.SecurityIdentifier.Value))
                        { throw new InvalidOperationException("Provisioning storage permits modification by another principal. Correct its permissions before retrying."); }
                    }
                    nearest = false;
                }
                string parent = Path.GetDirectoryName(current);
                if (parent == current) { break; }
                current = parent;
            }
        }

        internal static void RequireNoTransactions(string root, bool allowIncompleteInstallation = false)
        {
            foreach (string path in new string[] { Path.Combine(root, ".soai_install_in_progress"), Path.Combine(root, "data", "locks", "soai.update.lock.d"), Path.Combine(root, "data", "state", "backup_restore_journal.json") })
            {
                if (Exists(path) && !(allowIncompleteInstallation && Path.GetFileName(path) == ".soai_install_in_progress")) { throw new InvalidOperationException("Installation, update or restore needs completion or recovery. Finish it before provisioning."); }
            }
            foreach (string entry in Directory.GetFileSystemEntries(LauncherPaths.ToNativeFilesystemPath(root)))
            {
                string name = Path.GetFileName(entry);
                if (name.StartsWith(".soai_update_transaction_", StringComparison.Ordinal) || name.StartsWith(".soai_update_cleanup_", StringComparison.Ordinal))
                { throw new InvalidOperationException("A software update needs completion or recovery before provisioning."); }
            }
        }

        private static string PublishReservation(string path, int ownerPid, string ownerStart)
        {
            byte[] random = new byte[32];
            using (System.Security.Cryptography.RandomNumberGenerator generator = System.Security.Cryptography.RandomNumberGenerator.Create()) { generator.GetBytes(random); }
            string token = BitConverter.ToString(random).Replace("-", "").ToLowerInvariant();
            NativeFilesystemHandles.CreateProtectedDirectory(path, "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)");
            NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(path, "pid"), ownerPid.ToString(CultureInfo.InvariantCulture) + "\n");
            NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(path, "token"), token + "\n");
            NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(path, "owner-start-ms"), ownerStart + "\n");
            return token;
        }

        private static void ReleaseReservation(string path, string token)
        {
            string actualToken = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(path, "token"))).Trim();
            string actualPid = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(path, "pid"))).Trim();
            using (Process current = Process.GetCurrentProcess())
            {
                if (actualToken != token || actualPid != current.Id.ToString(CultureInfo.InvariantCulture)) { throw new InvalidOperationException("Provisioning ownership changed; reservation evidence has been retained for repair."); }
            }
            foreach (string name in new string[] { "owner-start-ms", "token", "pid" }) { File.Delete(LauncherPaths.ToNativeFilesystemPath(Path.Combine(path, name))); }
            Directory.Delete(LauncherPaths.ToNativeFilesystemPath(path));
        }

        private static int RunReserved(LauncherPaths paths, string[] arguments)
        {
            string lockRoot = Path.Combine(paths.RootDirectory, "data", "state", "locks");
            string admissionPath = Path.Combine(paths.RootDirectory, "data", "locks", "soai.installation.transaction.lock");
            string installDirectory = Path.Combine(lockRoot, "soai.install.lock.d");
            string runtimeDirectory = Path.Combine(lockRoot, "soai.runtime.lock.d");
            using (Mutex gate = NativeFilesystemHandles.OpenInstallerBootstrapGate(paths.RootDirectory, false))
            {
                RequireTrustedAncestors(paths.RootDirectory);
                RequireTrustedAncestors(lockRoot);
                RequireTrustedAncestors(admissionPath);
                List<SafeFileHandle> ancestors = NativeFilesystemHandles.RetainDirectoryAncestors(paths.RootDirectory);
                string installToken = null;
                string runtimeToken = null;
                bool treeExited = true;
                int? completedExit = null;
                try
                {
                    string python = paths.ResolveLaunchPythonExecutable();
                    Directory.CreateDirectory(LauncherPaths.ToNativeFilesystemPath(lockRoot));
                    Directory.CreateDirectory(LauncherPaths.ToNativeFilesystemPath(Path.GetDirectoryName(admissionPath)));
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(lockRoot));
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(Path.GetDirectoryName(admissionPath)));
                    string ownerStart;
                    using (Process current = Process.GetCurrentProcess())
                    using (FileStream admission = NativeFilesystemHandles.OpenAdmissionFile(admissionPath))
                    {
                        admission.Lock(0, 1);
                        RequireNoTransactions(paths.RootDirectory);
                        if (Exists(installDirectory) || Exists(runtimeDirectory)) { return ReportFailure("Another installation, startup or maintenance operation owns this installation. Wait for it or use repair before provisioning.", 3); }
                        double started = current.StartTime.ToUniversalTime().ToFileTimeUtc() / 10000000.0 - 11644473600.0;
                        ownerStart = ((long)Math.Floor(started * 1000.0)).ToString(CultureInfo.InvariantCulture);
                        installToken = PublishReservation(installDirectory, current.Id, ownerStart);
                        runtimeToken = PublishReservation(runtimeDirectory, current.Id, ownerStart);
                    }
                    Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_PATH", installDirectory);
                    Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_TOKEN", installToken);
                    Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_OWNER_START_MS", ownerStart);
                    BackendProcess.ConfigureBackendEnvironment(paths);
                    Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "1");
                    ConsoleCancelEventHandler cancellation = delegate(object sender, ConsoleCancelEventArgs eventArgs) { eventArgs.Cancel = true; };
                    Console.CancelKeyPress += cancellation;
                    int exitCode;
                    try
                    {
                        treeExited = false;
                        using (NativeBackendJob job = NativeBackendJob.StartConsoleProcess(NativeBackendJob.ResolveProcessPath(python, preserveExecutableNamespace: true), "-P -m app.cli.initial_user_entrypoint" + BackendProcess.BuildArgumentString(arguments), paths.RootDirectory))
                        {
                            job.ProcessHandle.WaitForExit();
                            exitCode = job.ExitCode;
                            completedExit = exitCode;
                        }
                        treeExited = true;
                    }
                    finally { Console.CancelKeyPress -= cancellation; }
                    return exitCode;
                }
                catch (Exception exception)
                {
                    if (completedExit.HasValue) { throw new ProvisioningOutcomeException(completedExit.Value, exception); }
                    if (!treeExited) { throw new ProvisioningOutcomeException(5, exception); }
                    throw;
                }
                finally
                {
                    try
                    {
                        if (treeExited && (installToken != null || runtimeToken != null))
                        {
                            using (FileStream admission = NativeFilesystemHandles.OpenAdmissionFile(admissionPath))
                            {
                                admission.Lock(0, 1);
                                if (runtimeToken != null) { ReleaseReservation(runtimeDirectory, runtimeToken); }
                                if (installToken != null) { ReleaseReservation(installDirectory, installToken); }
                            }
                        }
                    }
                    catch (Exception exception)
                    {
                        if (completedExit.HasValue) { throw new ProvisioningOutcomeException(completedExit.Value, exception); }
                        throw;
                    }
                    finally { foreach (SafeFileHandle ancestor in ancestors) { ancestor.Dispose(); } }
                }
            }
        }
    }
}
