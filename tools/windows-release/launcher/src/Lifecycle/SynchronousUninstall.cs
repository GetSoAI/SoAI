// SoAI Windows launcher SynchronousUninstall [SynchronousUninstall.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace SoAILauncher
{
    public static class SynchronousUninstall
    {
        private const string RecoveryArgument = "--soai-uninstall-root";
        private const string ProductKey = "Software\\SoAI";
        private const string UninstallKey = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SoAI";
        private const string StageNamePrefix = ".SoAI-Uninstall-";
        private const string InstallationRootRecord = "installation-root.txt";
        private const string SuccessRecord = "success.txt";
        private const string SuccessRecordText = "Uninstall completed.";
        private const string StageRemovalLogPrefix = "soai-uninstall-stage-removal-";
        private const string StageRemovalReadyPrefix = "stage-removal-ready-";
        private const string StageRemovalFailurePrefix = "stage-removal-failure-";
        private const string PowerShellArguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass";
        private const int StageRemovalWaitMilliseconds = 60000;

        internal static bool IsCommand(string image, string[] args)
        {
            return string.Equals(Path.GetFileName(image), "Uninstall.exe", StringComparison.OrdinalIgnoreCase)
                || (args.Length > 0 && args[0] == RecoveryArgument);
        }

        private static bool GuestRegistered(LauncherPaths paths, string plugin)
        {
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey service = machine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\" + WslDistribution.GuestName(paths, plugin)))
            {
                return service != null;
            }
        }

        public static void RetireGuest(string root)
        {
            LauncherPaths paths = LauncherPaths.FromRoot(root);
            foreach (string plugin in WslDistribution.GuestPlugins(paths))
            {
                RetireGuest(paths, plugin);
            }
        }

        private static void RetireGuest(LauncherPaths paths, string plugin)
        {
            WslDistribution distribution = new WslDistribution(paths, plugin);
            if (!GuestRegistered(paths, plugin) && !distribution.HasRetirementWork()
                && !WslPlatform.ProfileRetirementPending(paths, plugin)) { return; }
            InitialUserProvisioningCommand.RequireTrustedAncestors(Path.Combine(paths.RootDirectory, "soai.exe"));
            RequireRegularFile(Path.Combine(paths.RootDirectory, "soai.exe"));
            ServiceRegistration.RequireSuccessfulStop(paths.RootDirectory);
            foreach (string operation in new string[] { WslDistribution.Retire, WslDistribution.RemoveService })
            {
                int result = ServiceRegistration.RunGuestCommand(paths, new string[] { operation, plugin }, true);
                if (result == WslPlatform.RebootRequired)
                {
                    throw new Win32Exception(result, "Windows still holds the private WSL service profile. Restart Windows and run Uninstall again.");
                }
                if (result != 0)
                {
                    throw new Win32Exception(result, "Private WSL cleanup did not complete. Retry uninstall after verifying the SoAI service.");
                }
            }
            distribution.RequireReleasedStorage();
            Stopwatch elapsed = Stopwatch.StartNew();
            while (GuestRegistered(paths, plugin))
            {
                if (elapsed.Elapsed >= TimeSpan.FromSeconds(30))
                {
                    throw new TimeoutException("Windows has not released the private WSL service. Retry uninstall.");
                }
                Thread.Sleep(250);
            }
        }

        public static bool OwnsWindowsIntegration(string root)
        {
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey registration = machine.OpenSubKey(UninstallKey))
            {
                return registration != null && string.Equals(registration.GetValue("InstallLocation") as string, root, StringComparison.OrdinalIgnoreCase);
            }
        }

        internal static int Run(string image, string[] args)
        {
            string stage = null;
            LauncherPaths diagnosticPaths = null;
            List<SafeFileHandle> ancestors = new List<SafeFileHandle>();
            try
            {
                NativeBackendJob.PrepareTemporaryEnvironment();
                image = Path.GetFullPath(image);
                diagnosticPaths = LauncherPaths.FromRoot(Path.GetDirectoryName(image));
                string executableDirectory = diagnosticPaths.RootDirectory;
                image = Path.Combine(executableDirectory, Path.GetFileName(image));
                string root = executableDirectory;
                bool recovery = args.Length >= 2 && args[0] == RecoveryArgument;
                if (recovery)
                {
                    root = Path.GetFullPath(args[1]);
                    if (Directory.Exists(LauncherPaths.ToNativeFilesystemPath(root))) { root = LauncherPaths.FromRoot(root).RootDirectory; }
                    args = args.Skip(2).ToArray();
                    stage = executableDirectory;
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(stage));
                    string recorded = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, InstallationRootRecord)), Encoding.UTF8);
                    if (!string.Equals(recorded, root, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException("The uninstall recovery target does not match its retained evidence.");
                    }
                }
                if (args.Any(delegate(string argument) { return argument != "/S" && argument != "/REMOVEAPPDATA"; }))
                {
                    throw new ArgumentException("Uninstall accepts /S and /REMOVEAPPDATA.");
                }
                if (!PrivilegeState.IsElevated())
                {
                    ProcessStartInfo elevation = new ProcessStartInfo(image, BackendProcess.BuildArgumentString(
                        recovery ? new string[] { RecoveryArgument, root }.Concat(args).ToArray() : args));
                    elevation.UseShellExecute = true;
                    elevation.Verb = "runas";
                    using (Process elevated = Process.Start(elevation))
                    {
                        if (elevated == null || !elevated.WaitForExit(1800000)) { return 1; }
                        return elevated.ExitCode;
                    }
                }
                bool created;
                using (Mutex gate = new Mutex(false, "Global\\SoAI.WindowsInstaller.V1", out created))
                {
                    if (!created) { throw new InvalidOperationException("Another SoAI installer or uninstall operation is active."); }
                    {
                        string nativeRoot = LauncherPaths.ToNativeFilesystemPath(root);
                        ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(Path.GetDirectoryName(root)));
                        if (stage == null)
                        {
                            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                            using (RegistryKey registration = machine.OpenSubKey(UninstallKey))
                            {
                                if (registration != null && string.Equals(registration.GetValue("InstallLocation") as string, root, StringComparison.OrdinalIgnoreCase))
                                {
                                    string retained = registration.GetValue("SoAIRecoveryDirectory") as string;
                                    if (!string.IsNullOrWhiteSpace(retained))
                                    {
                                        RequireRegularFile(Path.Combine(retained, InstallationRootRecord));
                                        if (!string.Equals(File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(retained, InstallationRootRecord)), Encoding.UTF8), root, StringComparison.OrdinalIgnoreCase))
                                        {
                                            throw new InvalidOperationException("The uninstall recovery target conflicts with its retained evidence.");
                                        }
                                        stage = retained;
                                        ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(stage));
                                    }
                                }
                            }
                        }
                        if (stage == null)
                        {
                            List<SafeFileHandle> sources = NativeFilesystemHandles.RetainDirectoryAncestors(Path.Combine(root, "installer-support"));
                            try
                            {
                                foreach (string relative in new string[] { ".soai-install-root", "soai.exe.config", "installer-support\\Remove-SoAI.ps1", "installer-support\\Shared-SoAIResourceOwnership.ps1", "installer-support\\installed-files.txt", "installer-support\\UninstallWorker.exe" })
                                {
                                    RequireRegularFile(Path.Combine(root, relative));
                                }
                                stage = Path.Combine(Path.GetDirectoryName(root), StageNamePrefix + Guid.NewGuid().ToString("N"));
                                NativeFilesystemHandles.CreateProtectedDirectory(stage, InstallationSecurity.RootSecurity);
                                ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(stage));
                                foreach (string name in new string[] { "Remove-SoAI.ps1", "Shared-SoAIResourceOwnership.ps1", "installed-files.txt", "UninstallWorker.exe" })
                                {
                                    File.Copy(Path.Combine(nativeRoot, "installer-support", name), LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, name)), false);
                                }
                                RequireRegularFile(Path.Combine(root, "soai.exe"));
                                File.Copy(Path.Combine(nativeRoot, "soai.exe"), LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "soai-control.exe")), false);
                                File.Copy(Path.Combine(nativeRoot, "soai.exe.config"), LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "Uninstall.exe.config")), false);
                                NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(stage, InstallationRootRecord), root);
                                File.Copy(LauncherPaths.ToNativeFilesystemPath(image), LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "Uninstall.exe")), false);
                                SetRecoveryRegistration(root, stage);
                            }
                            finally { foreach (SafeFileHandle sourceHandle in sources) { sourceHandle.Dispose(); } }
                        }
                        if (image.StartsWith(root.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase))
                        {
                            string relocated = Path.Combine(stage, "completion-owner-" + Guid.NewGuid().ToString("N") + ".exe");
                            File.Move(LauncherPaths.ToNativeFilesystemPath(image), LauncherPaths.ToNativeFilesystemPath(relocated));
                            File.Copy(LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "Uninstall.exe")), LauncherPaths.ToNativeFilesystemPath(image), false);
                        }
                        Environment.CurrentDirectory = stage;
                        string inheritedTemp = Environment.GetEnvironmentVariable("TEMP");
                        string inheritedTmp = Environment.GetEnvironmentVariable("TMP");
                        Environment.SetEnvironmentVariable("TEMP", stage);
                        Environment.SetEnvironmentVariable("TMP", stage);
                        Environment.SetEnvironmentVariable("SOAI_UNINSTALL_OWNER_PID", Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture));
                        Environment.SetEnvironmentVariable("SOAI_UNINSTALL_OWNER_IMAGE", NativeBackendJob.ReadProcessImagePath(NativeBackendJob.GetCurrentProcess()));
                        string workerFailurePath = Path.Combine(stage, "worker-failure-" + Guid.NewGuid().ToString("N") + ".txt");
                        Environment.SetEnvironmentVariable("SOAI_INSTALLER_FAILURE_PATH", workerFailurePath);
                        Environment.SetEnvironmentVariable("SOAI_UNINSTALL_ROOT", root);
                        Environment.SetEnvironmentVariable("SOAI_UNINSTALL_SUPPORT_ROOT", stage);
                        string selectedPath = LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "selected-mode.txt"));
                        if (File.Exists(selectedPath))
                        {
                            string retainedSelection = File.ReadAllText(selectedPath, Encoding.ASCII).Trim();
                            if (retainedSelection != "all" && retainedSelection != "retain") { throw new InvalidOperationException("Uninstall recovery has no valid selected mode."); }
                            if (retainedSelection == "all" && !args.Contains("/REMOVEAPPDATA"))
                            {
                                args = args.Concat(new string[] { "/REMOVEAPPDATA" }).ToArray();
                            }
                            bool requestedAll = args.Contains("/REMOVEAPPDATA");
                            if (requestedAll == (retainedSelection == "all") && HasCompletedFilesystemCleanup(root, requestedAll))
                            {
                                return CompleteSuccessfulUninstall(root, stage, requestedAll, inheritedTemp, inheritedTmp);
                            }
                        }
                        string worker = Path.Combine(stage, "UninstallWorker.exe");
                        RequireRegularFile(worker);
                        string arguments = string.Join(" ", args) + " _?=" + root;
                        int result;
                        using (NativeBackendJob cleanup = NativeBackendJob.StartProcess(worker, arguments, stage, Path.Combine(stage, "cleanup.log"), false))
                        {
                            cleanup.Commit();
                            if (!cleanup.ProcessHandle.WaitForExit(1800000))
                            {
                                throw new TimeoutException("The uninstall worker is still running. Its recovery entrypoint and diagnostics were retained.");
                            }
                            result = cleanup.ExitCode;
                            Stopwatch settlement = Stopwatch.StartNew();
                            while (cleanup.HasActiveProcesses())
                            {
                                if (settlement.Elapsed >= TimeSpan.FromSeconds(30)) { throw new TimeoutException("Uninstall cleanup descendants remain active."); }
                                Thread.Sleep(25);
                            }
                        }
                        if (result != 0)
                        {
                            Console.Error.WriteLine("SoAI uninstall cleanup failed with exit code " + result.ToString(CultureInfo.InvariantCulture) + ". Retry the retained uninstall entrypoint. Diagnostic reference: " + stage);
                            if (File.Exists(LauncherPaths.ToNativeFilesystemPath(workerFailurePath)))
                            {
                                RequireRegularFile(workerFailurePath);
                                Console.Error.WriteLine("The specific uninstall cause is retained in the worker-failure record: " + workerFailurePath);
                            }
                            return result;
                        }
                        string selection = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(stage, "selected-mode.txt")), Encoding.ASCII).Trim();
                        if (selection != "retain" && selection != "all") { throw new InvalidOperationException("The uninstall worker did not report its selected cleanup mode."); }
                        return CompleteSuccessfulUninstall(root, stage, selection == "all", inheritedTemp, inheritedTmp);
                    }
                }
            }
            catch (Exception exception)
            {
                string reference = Guid.NewGuid().ToString("N");
                if (stage != null)
                {
                    try { NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(stage, "failure-" + reference + ".txt"), exception.ToString()); }
                    catch (Exception diagnosticFailure) { Console.Error.WriteLine("Uninstall diagnostics could not be saved: " + diagnosticFailure.GetType().Name); }
                }
                else { reference = LauncherDiagnostics.WriteStartupFailure(diagnosticPaths, exception); }
                string cause = exception is InvalidOperationException || exception is ArgumentException || exception is TimeoutException
                    ? exception.Message : exception is UnauthorizedAccessException || (exception is Win32Exception && ((Win32Exception)exception).NativeErrorCode == 5)
                        ? "Windows denied access to required uninstall files or registration." : "Windows could not verify uninstall cleanup.";
                Console.Error.WriteLine("SoAI uninstall did not complete. " + cause + " Retry its retained uninstall entrypoint or repair with SoAI Setup. Diagnostic reference: " + reference + ". Recovery directory: " + stage);
                return 1;
            }
            finally { foreach (SafeFileHandle ancestor in ancestors) { ancestor.Dispose(); } }
        }

        private static void RequireRegularFile(string path)
        {
            using (SafeFileHandle handle = NativeFilesystemHandles.CreateFile(LauncherPaths.ToNativeFilesystemPath(path), 0x80, 1, IntPtr.Zero, 3, 0x00200000, IntPtr.Zero))
            {
                NativeFilesystemHandles.FileHandleInformation information;
                if (handle.IsInvalid || !NativeFilesystemHandles.GetFileInformationByHandle(handle, out information)
                    || (information.Attributes & 0x410) != 0 || information.Links != 1)
                {
                    throw new InvalidOperationException("A required uninstall file is missing or cannot be safely verified. Registration was retained.");
                }
            }
        }

        private static void SetRecoveryRegistration(string root, string stage)
        {
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey registration = machine.OpenSubKey(UninstallKey, true))
            {
                if (registration == null || !string.Equals(registration.GetValue("InstallLocation") as string, root, StringComparison.OrdinalIgnoreCase)) { return; }
                string command = BackendProcess.Quote(Path.Combine(stage, "Uninstall.exe")) + " " + RecoveryArgument + " " + BackendProcess.Quote(root);
                registration.SetValue("UninstallString", command);
                registration.SetValue("QuietUninstallString", command + " /S");
                registration.SetValue("SoAIRecoveryDirectory", stage);
                registration.Flush();
            }
        }

        public static bool IsPluginPayloadAbsent(string root, string manifest)
        {
            string directory = LauncherPaths.ToNativeFilesystemPath(Path.Combine(root, "plugins"));
            uint attributes = NativeFilesystemHandles.GetFileAttributes(directory);
            if (attributes == uint.MaxValue)
            {
                int failure = Marshal.GetLastWin32Error();
                if (failure == 2 || failure == 3) { return true; }
                throw new Win32Exception(failure, "The retained plugin directory could not be inspected.");
            }
            if ((attributes & 0x410) != 0x10) { return false; }
            RequireRegularFile(manifest);
            const string prefix = @"plugins\";
            bool found = false;
            foreach (string line in File.ReadLines(LauncherPaths.ToNativeFilesystemPath(manifest)))
            {
                string relative = line.Trim().Replace('/', '\\');
                if (!relative.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) { continue; }
                string name = relative.Substring(prefix.Length);
                if (name.Length == 0 || name.EndsWith(".", StringComparison.Ordinal)
                    || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) { return false; }
                found = true;
                if (NativeFilesystemHandles.GetFileAttributes(Path.Combine(directory, name)) != uint.MaxValue) { return false; }
                int error = Marshal.GetLastWin32Error();
                if (error != 2 && error != 3) { throw new Win32Exception(error, "A plugin file could not be inspected."); }
            }
            return found;
        }

        public static bool HasCompletedFilesystemCleanup(string root, bool removeData)
        {
            string nativeRoot = LauncherPaths.ToNativeFilesystemPath(root);
            uint attributes = NativeFilesystemHandles.GetFileAttributes(nativeRoot);
            if (attributes == uint.MaxValue)
            {
                int failure = Marshal.GetLastWin32Error();
                if (failure == 2 || failure == 3) { return removeData; }
                throw new Win32Exception(failure, "The uninstall root could not be inspected.");
            }
            if ((attributes & 0x410) != 0x10) { throw new InvalidOperationException("The uninstall root is not a verified directory."); }
            foreach (string entry in Directory.GetFileSystemEntries(nativeRoot))
            {
                string name = Path.GetFileName(entry);
                if (string.Equals(name, ".soai-install-root", StringComparison.OrdinalIgnoreCase)) { continue; }
                if (removeData) { return false; }
                if (string.Equals(name, "data", StringComparison.OrdinalIgnoreCase)) { continue; }
                if (string.Equals(name, "plugins", StringComparison.OrdinalIgnoreCase))
                {
                    string support = Path.Combine(root, "installer-support");
                    if ((NativeFilesystemHandles.GetFileAttributes(LauncherPaths.ToNativeFilesystemPath(support)) & 0x410) != 0x10
                        || !IsPluginPayloadAbsent(root, Path.Combine(support, "installed-files.txt"))) { return false; }
                    continue;
                }
                if (!string.Equals(name, "installer-support", StringComparison.OrdinalIgnoreCase) || !Directory.Exists(entry)) { return false; }
                foreach (string supportEntry in Directory.GetFileSystemEntries(entry))
                {
                    string supportName = Path.GetFileName(supportEntry);
                    if (!string.Equals(supportName, "Remove-SoAI.ps1", StringComparison.OrdinalIgnoreCase)
                        && !string.Equals(supportName, "Shared-SoAIResourceOwnership.ps1", StringComparison.OrdinalIgnoreCase)
                        && !string.Equals(supportName, "installed-files.txt", StringComparison.OrdinalIgnoreCase)) { return false; }
                }
            }
            return true;
        }

        private static void VerifyPostconditions(string root, string stage, bool removeData)
        {
            string nativeRoot = LauncherPaths.ToNativeFilesystemPath(root);
            if (!HasCompletedFilesystemCleanup(root, removeData))
            {
                throw new InvalidOperationException("The selected uninstall mode retained application entries.");
            }
            if (!ServiceRegistration.WaitForStopped(root, TimeSpan.Zero)) { throw new InvalidOperationException("The SoAI service is still running."); }
            string verificationPath = Path.Combine(stage, "verified-" + Guid.NewGuid().ToString("N") + ".txt");
            string arguments = PowerShellArguments + " -File " + BackendProcess.Quote(Path.Combine(stage, "Remove-SoAI.ps1"))
                + " -Mode VerifyUninstall -InstallRoot " + BackendProcess.Quote(root)
                + " -ControlLauncherPath " + BackendProcess.Quote(Path.Combine(stage, "soai-control.exe"))
                + " -VerificationPath " + BackendProcess.Quote(verificationPath)
                + (removeData ? " -RemoveApplicationData" : string.Empty);
            using (NativeBackendJob verification = NativeBackendJob.StartProcess(SystemPowerShellPath(), arguments, stage, Path.Combine(stage, "verification.log"), false))
            {
                if (!verification.ProcessHandle.WaitForExit(60000) || verification.ExitCode != 0
                    || !File.Exists(LauncherPaths.ToNativeFilesystemPath(verificationPath))
                    || File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(verificationPath), Encoding.UTF8) != (removeData ? "all" : "retain") + "\n" + root)
                {
                    throw new InvalidOperationException("The selected uninstall mode did not satisfy shared ownership postconditions.");
                }
            }
            if (removeData && Directory.Exists(nativeRoot))
            {
                string marker = Path.Combine(nativeRoot, ".soai-install-root");
                if (File.Exists(marker)) { RequireRegularFile(marker); File.Delete(marker); }
                Directory.Delete(nativeRoot, false);
            }
        }

        private static void RemoveRegistration(string root)
        {
            ServiceRegistration.ClearStopDeadline(root, null);
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            {
                bool removeProduct;
                using (RegistryKey product = machine.OpenSubKey(ProductKey))
                {
                    removeProduct = product != null && string.Equals(product.GetValue("InstallDir") as string, root, StringComparison.OrdinalIgnoreCase);
                }
                bool removeUninstall;
                using (RegistryKey uninstall = machine.OpenSubKey(UninstallKey))
                {
                    removeUninstall = uninstall != null && string.Equals(uninstall.GetValue("InstallLocation") as string, root, StringComparison.OrdinalIgnoreCase);
                }
                if (removeProduct) { machine.DeleteSubKeyTree(ProductKey, false); }
                if (removeUninstall) { machine.DeleteSubKeyTree(UninstallKey, false); }
                machine.Flush();
            }
        }

        private static string SystemPowerShellPath()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe");
        }

        private static int CompleteSuccessfulUninstall(string root, string stage, bool removeData, string inheritedTemp, string inheritedTmp)
        {
            VerifyPostconditions(root, stage, removeData);
            RecordSuccessfulCompletion(stage);
            RemoveRegistration(root);
            Environment.SetEnvironmentVariable("TEMP", inheritedTemp);
            Environment.SetEnvironmentVariable("TMP", inheritedTmp);
            HandOffStageRemoval(root, stage);
            return 0;
        }

        private static void RecordSuccessfulCompletion(string stage)
        {
            string marker = Path.Combine(stage, SuccessRecord);
            if (NativeFilesystemHandles.GetFileAttributes(LauncherPaths.ToNativeFilesystemPath(marker)) == uint.MaxValue)
            {
                int failure = Marshal.GetLastWin32Error();
                if (failure != 2) { throw new Win32Exception(failure, "The uninstall completion record could not be inspected."); }
                NativeFilesystemHandles.WriteNewDurableFile(marker, SuccessRecordText);
            }
            RequireSuccessRecord(stage);
        }

        private static void RequireSuccessRecord(string stage)
        {
            string marker = Path.Combine(stage, SuccessRecord);
            RequireRegularFile(marker);
            if (!File.ReadAllBytes(LauncherPaths.ToNativeFilesystemPath(marker)).SequenceEqual(new UTF8Encoding(false).GetBytes(SuccessRecordText)))
            {
                throw new InvalidOperationException("The uninstall completion record is not valid. It was retained for inspection.");
            }
        }

        private static string RequireCompletionEvidence(string stage)
        {
            RequireSuccessRecord(stage);
            string record = Path.Combine(stage, InstallationRootRecord);
            RequireRegularFile(record);
            string root = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(record), Encoding.UTF8);
            if (!LauncherPaths.IsAbsoluteFilesystemPath(root) || !string.Equals(Path.GetFullPath(root), root, StringComparison.Ordinal)
                || string.Equals(root, stage, StringComparison.OrdinalIgnoreCase)
                || !string.Equals(Path.GetDirectoryName(root), Path.GetDirectoryName(stage), StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException("The uninstall installation record does not identify a sibling installation folder.");
            }
            return root;
        }

        private static void HandOffStageRemoval(string root, string stage)
        {
            string reference = Guid.NewGuid().ToString("N");
            NativeFilesystemHandles.FileHandleInformation? identity = null;
            NativeBackendJob finalizer = null;
            bool committed = false;
            Exception failure = null;
            try
            {
                identity = ReadEntryIdentity(stage, true);
                string temporary;
                List<SafeFileHandle> logAncestors;
                try
                {
                    temporary = LauncherPaths.FromRoot(Path.GetTempPath()).RootDirectory;
                    logAncestors = NativeFilesystemHandles.RetainDirectoryAncestors(temporary);
                }
                catch (Exception unavailable)
                {
                    if (!(unavailable is Win32Exception) && !(unavailable is InvalidOperationException) && !(unavailable is IOException)) { throw; }
                    throw new InvalidOperationException("The Windows temporary folder is unavailable for the staging folder finalizer log.", unavailable);
                }
                try
                {
                    if (IsSameOrInside(temporary, stage) || IsSameOrInside(temporary, root))
                    {
                        throw new InvalidOperationException("The Windows temporary folder is inside the uninstall staging or installation folder.");
                    }
                    string control = Path.Combine(stage, "soai-control.exe");
                    RequireRegularFile(control);
                    if (!string.Equals(RequireCompletionEvidence(stage), root, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException("The uninstall completion evidence identifies another installation.");
                    }
                    string logPath = Path.Combine(temporary, StageRemovalLogPrefix + reference + ".log");
                    int ownerProcessId;
                    long ownerStartTicks;
                    using (Process current = Process.GetCurrentProcess())
                    {
                        ownerProcessId = current.Id;
                        ownerStartTicks = current.StartTime.ToUniversalTime().Ticks;
                    }
                    string command = "$ErrorActionPreference = 'Stop'\n"
                        + "[AppContext]::SetSwitch('Switch.System.IO.UseLegacyPathHandling', $false)\n"
                        + "[AppContext]::SetSwitch('Switch.System.IO.BlockLongPaths', $false)\n"
                        + "[Reflection.Assembly]::Load([IO.File]::ReadAllBytes(" + PowerShellText(LauncherPaths.ToNativeFilesystemPath(control)) + ")) | Out-Null\n"
                        + "exit ([SoAILauncher.SynchronousUninstall]::RemoveCompletedStage(" + PowerShellText(stage) + ", " + PowerShellText(reference) + ", "
                        + ownerProcessId.ToString(CultureInfo.InvariantCulture) + ", " + ownerStartTicks.ToString(CultureInfo.InvariantCulture) + ", " + PowerShellText(logPath) + "))\n";
                    finalizer = NativeBackendJob.StartProcess(SystemPowerShellPath(), PowerShellArguments + " -EncodedCommand " + Convert.ToBase64String(Encoding.Unicode.GetBytes(command)),
                        Environment.GetFolderPath(Environment.SpecialFolder.System), logPath, false);
                }
                finally { foreach (SafeFileHandle ancestor in logAncestors) { ancestor.Dispose(); } }
                AwaitStageRemovalAcknowledgement(finalizer, Path.Combine(stage, StageRemovalReadyPrefix + reference + ".txt"));
                finalizer.Commit();
                committed = true;
            }
            catch (Exception handoffFailure) { failure = handoffFailure; }
            bool ownershipVerified = true;
            if (finalizer != null)
            {
                try { finalizer.Dispose(); }
                catch (Exception disposalFailure)
                {
                    ownershipVerified = committed;
                    failure = failure == null ? disposalFailure : new AggregateException(failure, disposalFailure);
                }
            }
            if (failure == null) { return; }
            try
            {
                if (committed)
                {
                    Console.Error.WriteLine("The SoAI uninstall staging folder removal continues in its finalizer. Its handoff cleanup reported: " + failure.Message);
                    return;
                }
                if (!ownershipVerified)
                {
                    failure = new InvalidOperationException("The uninstall staging folder finalizer could not be confirmed stopped, so cleanup ownership is uncertain.", failure);
                }
                ReportStageRemovalFailure(stage, identity, reference, failure, 0, ownershipVerified, Console.Error);
            }
            catch (Exception reportingFailure)
            {
                try { Console.Error.WriteLine("SoAI uninstall completed, but its staging folder cleanup could not be reported: " + reportingFailure.Message + " Staging folder: " + stage); }
                catch (IOException) { }
            }
        }

        private static string PowerShellText(string value)
        {
            return "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + Convert.ToBase64String(new UTF8Encoding(false).GetBytes(value)) + "')))";
        }

        private static void AwaitStageRemovalAcknowledgement(NativeBackendJob finalizer, string readyPath)
        {
            string expected = finalizer.ProcessHandle.Id.ToString(CultureInfo.InvariantCulture);
            Stopwatch deadline = Stopwatch.StartNew();
            while (true)
            {
                string acknowledgement = ReadAcknowledgement(readyPath);
                if (acknowledgement != null)
                {
                    if (!string.Equals(acknowledgement, expected, StringComparison.Ordinal))
                    {
                        throw new InvalidOperationException("The uninstall staging folder removal acknowledgement does not identify its finalizer.");
                    }
                    if (finalizer.HasExited)
                    {
                        throw new InvalidOperationException("The uninstall staging folder finalizer exited after acknowledging its handoff.");
                    }
                    return;
                }
                if (finalizer.HasExited)
                {
                    throw new InvalidOperationException("The uninstall staging folder finalizer exited with code " + finalizer.ExitCode.ToString(CultureInfo.InvariantCulture) + " before acknowledging its handoff.");
                }
                if (deadline.ElapsedMilliseconds >= StageRemovalWaitMilliseconds)
                {
                    throw new TimeoutException("The uninstall staging folder finalizer did not acknowledge its handoff within 60 seconds.");
                }
                Thread.Sleep(50);
            }
        }

        private static string ReadAcknowledgement(string path)
        {
            byte[] content;
            try
            {
                using (FileStream stream = new FileStream(LauncherPaths.ToNativeFilesystemPath(path), FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    if (stream.Length > 32) { throw new InvalidOperationException("The uninstall staging folder removal acknowledgement is malformed."); }
                    content = new byte[stream.Length];
                    int offset = 0;
                    while (offset < content.Length)
                    {
                        int read = stream.Read(content, offset, content.Length - offset);
                        if (read == 0) { throw new InvalidOperationException("The uninstall staging folder removal acknowledgement changed while it was read."); }
                        offset += read;
                    }
                }
            }
            catch (FileNotFoundException) { return null; }
            catch (IOException exception)
            {
                if ((exception.HResult & 0xFFFF) == 32) { return null; }
                throw;
            }
            RequireRegularFile(path);
            return new UTF8Encoding(false, true).GetString(content);
        }

        public static int RemoveCompletedStage(string stage, string reference, int ownerProcessId, long ownerStartTicks, string logPath)
        {
            List<SafeFileHandle> ancestors = new List<SafeFileHandle>();
            Process owner = null;
            try
            {
                NativeFilesystemHandles.FileHandleInformation stageIdentity;
                NativeFilesystemHandles.FileHandleInformation logIdentity;
                string root;
                try
                {
                    if (ownerProcessId <= 0 || ownerStartTicks <= 0 || reference == null || !Regex.IsMatch(reference, "\\A[0-9a-f]{32}\\z", RegexOptions.CultureInvariant)
                        || !IsCanonicalPath(stage) || !Regex.IsMatch(Path.GetFileName(stage), "\\A" + Regex.Escape(StageNamePrefix) + "[0-9a-f]{32}\\z", RegexOptions.CultureInvariant)
                        || !IsCanonicalPath(logPath) || !string.Equals(Path.GetFileName(logPath), StageRemovalLogPrefix + reference + ".log", StringComparison.Ordinal))
                    {
                        throw new ArgumentException("The uninstall staging folder removal handoff is invalid.");
                    }
                    string logDirectory = Path.GetDirectoryName(logPath);
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(Path.GetDirectoryName(stage)));
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(logDirectory));
                    stageIdentity = ReadEntryIdentity(stage, true);
                    root = RequireCompletionEvidence(stage);
                    if (IsSameOrInside(logDirectory, stage) || IsSameOrInside(logDirectory, root))
                    {
                        throw new ArgumentException("The uninstall staging folder removal log is not outside the staging and installation folders.");
                    }
                    logIdentity = ReadEntryIdentity(logPath, false);
                    if (RegistrationReferencesStage(stage))
                    {
                        throw new InvalidOperationException("Windows uninstall registration still references this staging folder.");
                    }
                    InspectStage(stage, stageIdentity);
                    owner = OpenVerifiedOwner(ownerProcessId, ownerStartTicks);
                    using (Process current = Process.GetCurrentProcess())
                    {
                        NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(stage, StageRemovalReadyPrefix + reference + ".txt"), current.Id.ToString(CultureInfo.InvariantCulture));
                    }
                }
                catch (Exception rejection)
                {
                    Console.Out.WriteLine("SoAI rejected the uninstall staging folder removal handoff and changed nothing: " + rejection);
                    return 2;
                }
                int removed = 0;
                try
                {
                    if (owner != null && !owner.WaitForExit(StageRemovalWaitMilliseconds))
                    {
                        throw new TimeoutException("The uninstall completion owner did not exit within 60 seconds.");
                    }
                    if (!IsRetainedStage(stage, stageIdentity) || !string.Equals(RequireCompletionEvidence(stage), root, StringComparison.OrdinalIgnoreCase) || RegistrationReferencesStage(stage))
                    {
                        throw new InvalidOperationException("The uninstall staging folder or its completion evidence changed after the handoff.");
                    }
                    RemoveStageTree(stage, stageIdentity, ref removed);
                }
                catch (Exception failure)
                {
                    ReportStageRemovalFailure(stage, stageIdentity, reference, failure, removed, !(failure is InvalidOperationException), Console.Out);
                    return 1;
                }
                try
                {
                    using (StageEntry log = OpenStageEntry(logPath, true))
                    {
                        if (!IsSameEntry(log.Information, logIdentity)) { throw new InvalidOperationException("The removal log was replaced."); }
                        NativeFilesystemHandles.SetDeleteDisposition(log.Handle, "The removal log could not be removed.");
                    }
                }
                catch (Exception logFailure)
                {
                    Console.Out.WriteLine("SoAI removed the uninstall staging folder " + stage + ", but this removal log was retained: " + logFailure.Message);
                    return 3;
                }
                return 0;
            }
            finally
            {
                if (owner != null) { owner.Dispose(); }
                foreach (SafeFileHandle ancestor in ancestors) { ancestor.Dispose(); }
            }
        }

        private static bool IsCanonicalPath(string path)
        {
            if (string.IsNullOrEmpty(path) || !LauncherPaths.IsAbsoluteFilesystemPath(path)
                || !string.Equals(LauncherPaths.RemoveWindowsPathNamespace(path), path, StringComparison.Ordinal)
                || !string.Equals(Path.GetFullPath(path), path, StringComparison.Ordinal))
            {
                return false;
            }
            string parent = Path.GetDirectoryName(path);
            return !string.IsNullOrEmpty(parent) && !string.IsNullOrEmpty(Path.GetFileName(path))
                && string.Equals(LauncherPaths.FromRoot(parent).RootDirectory, parent, StringComparison.OrdinalIgnoreCase);
        }

        private static bool IsSameOrInside(string path, string container)
        {
            return string.Equals(path, container, StringComparison.OrdinalIgnoreCase)
                || path.StartsWith(container.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase);
        }

        private static bool RegistrationReferencesStage(string stage)
        {
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey registration = machine.OpenSubKey(UninstallKey))
            {
                if (registration == null) { return false; }
                foreach (string name in new string[] { "SoAIRecoveryDirectory", "UninstallString", "QuietUninstallString" })
                {
                    string value = registration.GetValue(name) as string;
                    if (value != null && value.IndexOf(stage, StringComparison.OrdinalIgnoreCase) >= 0) { return true; }
                }
                return false;
            }
        }

        private static Process OpenVerifiedOwner(int ownerProcessId, long ownerStartTicks)
        {
            Process owner;
            try { owner = Process.GetProcessById(ownerProcessId); }
            catch (ArgumentException) { return null; }
            try
            {
                IntPtr ownerHandle = owner.Handle;
                if (ownerHandle == IntPtr.Zero)
                {
                    throw new InvalidOperationException("The uninstall completion owner cannot be verified.");
                }
                if (owner.HasExited || owner.StartTime.ToUniversalTime().Ticks != ownerStartTicks)
                {
                    owner.Dispose();
                    return null;
                }
                return owner;
            }
            catch
            {
                owner.Dispose();
                throw;
            }
        }

        private sealed class StageEntry : IDisposable
        {
            public readonly string Path;
            public readonly SafeFileHandle Handle;
            public readonly NativeFilesystemHandles.FileHandleInformation Information;
            public readonly List<StageEntry> Children = new List<StageEntry>();

            public StageEntry(string path, SafeFileHandle handle, NativeFilesystemHandles.FileHandleInformation information)
            {
                Path = path;
                Handle = handle;
                Information = information;
            }

            public bool IsDirectory { get { return (Information.Attributes & 0x10) != 0; } }

            public void Dispose()
            {
                foreach (StageEntry child in Children) { child.Dispose(); }
                Handle.Dispose();
            }
        }

        private static StageEntry OpenStageEntry(string path, bool deletion)
        {
            string nativePath = LauncherPaths.ToNativeFilesystemPath(path);
            SafeFileHandle handle = NativeFilesystemHandles.CreateFile(nativePath, deletion ? 0x10180u : 0x80u, deletion ? 3u : 7u, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
            NativeFilesystemHandles.FileHandleInformation information;
            uint pathAttributes = uint.MaxValue;
            if (handle.IsInvalid || !NativeFilesystemHandles.GetFileInformationByHandle(handle, out information)
                || (pathAttributes = NativeFilesystemHandles.GetFileAttributes(nativePath)) == uint.MaxValue)
            {
                int failure = Marshal.GetLastWin32Error();
                handle.Dispose();
                throw new Win32Exception(failure, "An uninstall staging entry could not be opened: " + path);
            }
            if (((information.Attributes | pathAttributes) & 0x400) != 0 || ((information.Attributes & 0x10) == 0 && information.Links != 1))
            {
                handle.Dispose();
                throw new InvalidOperationException("An uninstall staging entry is a link and was retained for inspection: " + path);
            }
            return new StageEntry(path, handle, information);
        }

        private static NativeFilesystemHandles.FileHandleInformation ReadEntryIdentity(string path, bool directory)
        {
            using (StageEntry entry = OpenStageEntry(path, false))
            {
                if (entry.IsDirectory != directory)
                {
                    throw new InvalidOperationException("An uninstall staging entry has an unexpected type: " + path);
                }
                return entry.Information;
            }
        }

        private static bool IsSameEntry(NativeFilesystemHandles.FileHandleInformation current, NativeFilesystemHandles.FileHandleInformation retained)
        {
            return current.VolumeSerial == retained.VolumeSerial && current.IndexHigh == retained.IndexHigh && current.IndexLow == retained.IndexLow;
        }

        private static bool IsRetainedStage(string stage, NativeFilesystemHandles.FileHandleInformation identity)
        {
            try { return IsSameEntry(ReadEntryIdentity(stage, true), identity); }
            catch (Win32Exception) { return false; }
            catch (InvalidOperationException) { return false; }
        }

        private static StageEntry OpenStageTree(string stage, NativeFilesystemHandles.FileHandleInformation identity, bool deletion)
        {
            StageEntry root = OpenStageEntry(stage, deletion);
            try
            {
                if (!root.IsDirectory || !IsSameEntry(root.Information, identity))
                {
                    throw new InvalidOperationException("The uninstall staging folder was replaced and was retained for inspection.");
                }
                Stack<StageEntry> pending = new Stack<StageEntry>();
                pending.Push(root);
                while (pending.Count > 0)
                {
                    StageEntry directory = pending.Pop();
                    foreach (string child in Directory.EnumerateFileSystemEntries(LauncherPaths.ToNativeFilesystemPath(directory.Path)))
                    {
                        StageEntry entry = OpenStageEntry(Path.Combine(directory.Path, Path.GetFileName(child)), deletion);
                        directory.Children.Add(entry);
                        if (entry.IsDirectory) { pending.Push(entry); }
                    }
                }
                return root;
            }
            catch
            {
                root.Dispose();
                throw;
            }
        }

        private static List<string> InspectStage(string stage, NativeFilesystemHandles.FileHandleInformation identity)
        {
            List<string> entries = new List<string>();
            using (StageEntry root = OpenStageTree(stage, identity, false))
            {
                AddChildrenFirst(root, entries);
            }
            return entries;
        }

        private static void AddChildrenFirst(StageEntry entry, List<string> entries)
        {
            foreach (StageEntry child in entry.Children) { AddChildrenFirst(child, entries); }
            entries.Add(entry.Path);
        }

        private static void RemoveStageTree(string stage, NativeFilesystemHandles.FileHandleInformation identity, ref int removed)
        {
            Stopwatch budget = Stopwatch.StartNew();
            int delay = 50;
            while (true)
            {
                try
                {
                    using (StageEntry root = OpenStageTree(stage, identity, true))
                    {
                        DeleteChildrenFirst(root, ref removed);
                    }
                    return;
                }
                catch (Exception failure)
                {
                    Win32Exception nativeFailure = failure as Win32Exception;
                    bool retryable = nativeFailure != null
                        ? Array.IndexOf(new int[] { 2, 3, 5, 32, 33, 145 }, nativeFailure.NativeErrorCode) >= 0
                        : failure is IOException || failure is UnauthorizedAccessException;
                    if (!retryable || budget.ElapsedMilliseconds + delay > StageRemovalWaitMilliseconds) { throw; }
                    Console.Out.WriteLine("Retrying the uninstall staging folder removal after: " + failure.Message);
                }
                Thread.Sleep(delay);
                delay = Math.Min(delay * 2, 2000);
            }
        }

        private static void DeleteChildrenFirst(StageEntry entry, ref int removed)
        {
            foreach (StageEntry child in entry.Children) { DeleteChildrenFirst(child, ref removed); }
            if ((entry.Information.Attributes & 0x1) != 0)
            {
                NativeFilesystemHandles.ClearReadOnlyAttribute(entry.Handle, entry.Information.Attributes, "An uninstall staging entry could not be made writable: " + entry.Path);
            }
            NativeFilesystemHandles.SetDeleteDisposition(entry.Handle, "An uninstall staging entry could not be removed: " + entry.Path);
            entry.Handle.Dispose();
            removed++;
        }

        private static void ReportStageRemovalFailure(string stage, NativeFilesystemHandles.FileHandleInformation? identity, string reference, Exception cause, int removed, bool scheduleRestart, TextWriter output)
        {
            output.WriteLine("SoAI uninstall completed, but its staging folder " + stage + " could not be removed immediately (reference " + reference + ", "
                + removed.ToString(CultureInfo.InvariantCulture) + " entries removed before the failure): " + cause);
            bool retained = identity.HasValue && IsRetainedStage(stage, identity.Value);
            if (retained)
            {
                try
                {
                    NativeFilesystemHandles.WriteNewDurableFile(Path.Combine(stage, StageRemovalFailurePrefix + reference + ".txt"),
                        "Staging folder: " + stage + "\r\nReference: " + reference + "\r\nEntries removed before the failure: " + removed.ToString(CultureInfo.InvariantCulture) + "\r\n" + cause);
                }
                catch (Exception recordFailure) { output.WriteLine("The staging folder failure record could not be saved: " + recordFailure.Message); }
            }
            if (!retained)
            {
                output.WriteLine("The staging folder could not be verified, so nothing was written to it or scheduled for removal.");
                return;
            }
            if (!scheduleRestart)
            {
                output.WriteLine("The staging folder was retained for inspection and was not scheduled for removal.");
                return;
            }
            List<string> entries;
            try { entries = InspectStage(stage, identity.Value); }
            catch (Exception revalidationFailure)
            {
                output.WriteLine("The staging folder could not be revalidated and was not scheduled for removal: " + revalidationFailure.Message);
                return;
            }
            int accepted = 0;
            foreach (string entry in entries)
            {
                try
                {
                    NativeFilesystemHandles.ScheduleRemovalAtRestart(entry);
                    accepted++;
                    output.WriteLine("Removal was scheduled for the next Windows restart: " + entry);
                }
                catch (Win32Exception schedulingFailure) { output.WriteLine("Windows did not accept restart removal of " + entry + ": " + schedulingFailure.Message); }
            }
            output.WriteLine(accepted == entries.Count
                ? "Removal of the staging folder was scheduled for the next Windows restart."
                : "Removal was scheduled for only " + accepted.ToString(CultureInfo.InvariantCulture) + " of " + entries.Count.ToString(CultureInfo.InvariantCulture)
                    + " staging entries; the remaining entries stay in " + stage + ".");
        }
    }
}
