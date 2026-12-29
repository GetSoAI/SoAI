// SoAI Windows launcher UpdateRecovery [UpdateRecovery.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal static class UpdateRecovery
    {
        private const string TransactionPrefix = ".soai_update_transaction_";
        private const string RestorationArgument = "--soai-restore-update";
        private static readonly int RecoveryProcessTimeoutMilliseconds = (int)TimeSpan.FromMinutes(30).TotalMilliseconds;
        private static readonly TimeSpan RestorationHandoffTimeout = TimeSpan.FromMinutes(2);

        private static void CompleteTerminalRecovery(LauncherPaths paths)
        {
            string cleanupPython = paths.ResolveBootstrapPythonExecutable();
            string cleanupBackend = Path.Combine(paths.RootDirectory, "backend");
            string cleanupCode = @"import sys
from app.updater.software_update.recovery_bootstrap import resolve_update_recovery_package_paths
sys.path.extend(resolve_update_recovery_package_paths(sys.argv[1]))
from app.updater.software_update.install_transaction_recovery import recover_interrupted_update_transactions
from core.logging.trace import get_logger
recovered = recover_interrupted_update_transactions(
    sys.argv[1], get_logger('SoAI.app.updater.windows_startup_cleanup'),
    allow_pending_activation=True, allow_restoration=False,
)
raise SystemExit(0 if recovered else 1)
";
            string cleanupLog = Path.Combine(paths.RootDirectory, "data", "logs", "soai-recovery-cleanup-" + Guid.NewGuid().ToString("N") + ".log");
            string previousPythonPath = Environment.GetEnvironmentVariable("PYTHONPATH");
            string previousBytecode = Environment.GetEnvironmentVariable("PYTHONDONTWRITEBYTECODE");
            try
            {
                Environment.SetEnvironmentVariable("PYTHONPATH", cleanupBackend);
                Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "1");
                using (NativeBackendJob cleanup = NativeBackendJob.StartProcess(
                    cleanupPython, "-P -S -c " + BackendProcess.Quote(cleanupCode) + " " + BackendProcess.Quote(paths.RootDirectory), paths.RootDirectory, cleanupLog, allowBreakaway: false))
                {
                    if (!cleanup.ProcessHandle.WaitForExit(RecoveryProcessTimeoutMilliseconds))
                    {
                        throw new TimeoutException("Update transaction cleanup did not finish; preserve the recovery evidence.");
                    }
                    if (cleanup.ProcessHandle.ExitCode != 0)
                    {
                        throw new InvalidOperationException("Shared update cleanup rejected startup. See the recovery cleanup log.");
                    }
                }
            }
            finally
            {
                Environment.SetEnvironmentVariable("PYTHONPATH", previousPythonPath);
                Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", previousBytecode);
            }
        }

        public static string InspectRequiredRestoration(LauncherPaths paths)
        {
            RecoverAbandonedInstallationOwnership(paths);
            string[] transactions = Directory.GetFileSystemEntries(paths.RootDirectory, TransactionPrefix + "*");
            if (transactions.Length == 0
                && Directory.GetFileSystemEntries(paths.RootDirectory, ".soai_update_cleanup_*").Length == 0)
            {
                return null;
            }
            string recoveryPython = Path.Combine(paths.StandalonePythonDirectory, "python.exe");
            string recoveryBackend = Path.Combine(paths.RootDirectory, "backend");
            bool pendingCandidateStartup = false;
            foreach (string transaction in transactions)
            {
                if ((File.GetAttributes(transaction) & FileAttributes.ReparsePoint) != 0 || !Directory.Exists(transaction))
                {
                    throw new InvalidOperationException("Update transaction storage is invalid; preserve it for repair.");
                }
                if (transactions.Length == 1
                    && File.Exists(Path.Combine(transaction, "activation_pending"))
                    && !File.Exists(Path.Combine(transaction, "activation_failed"))
                    && !File.Exists(Path.Combine(transaction, "activation_process.json"))
                    && !File.Exists(Path.Combine(transaction, "success_complete"))
                    && !File.Exists(Path.Combine(transaction, "rollback_complete")))
                {
                    pendingCandidateStartup = true;
                    continue;
                }
                string retainedPython = Path.Combine(transaction, "recovery_runtime", "python.exe");
                string retainedBackend = Path.Combine(transaction, "old", "backend");
                if (File.Exists(retainedPython) && Directory.Exists(retainedBackend))
                {
                    recoveryPython = retainedPython;
                    recoveryBackend = retainedBackend;
                    break;
                }
            }
            if (pendingCandidateStartup)
            {
                recoveryPython = paths.ResolveLaunchPythonExecutable();
            }
            if (!File.Exists(recoveryPython) || !Directory.Exists(recoveryBackend))
            {
                throw new InvalidOperationException("Update recovery bootstrap is missing; preserve the installation for repair.");
            }
            string query = @"import json, sys
from app.updater.software_update.recovery_bootstrap import resolve_update_recovery_package_paths
sys.path.extend(resolve_update_recovery_package_paths(sys.argv[1]))
from app.updater.software_update.install_transaction_recovery_plan import inspect_update_restorations
print(json.dumps(inspect_update_restorations(sys.argv[1])))
";
            if (pendingCandidateStartup)
            {
                query = @"import json, sys
from app.updater.software_update.install_transaction_recovery_plan import admit_pending_update_startup
from core.errors.exceptions import StateError
if not admit_pending_update_startup(sys.argv[1]):
    raise StateError('Pending update startup changed. Restart the SoAI launcher to reconcile its current state.')
print(json.dumps([]))
";
            }
            string queryLog = Path.Combine(paths.RootDirectory, "data", "logs", "soai-recovery-inspection-" + Guid.NewGuid().ToString("N") + ".log");
            string previousPythonPath = Environment.GetEnvironmentVariable("PYTHONPATH");
            string previousBytecode = Environment.GetEnvironmentVariable("PYTHONDONTWRITEBYTECODE");
            try
            {
                Environment.SetEnvironmentVariable("PYTHONPATH", recoveryBackend);
                Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", "1");
                using (NativeBackendJob inspection = NativeBackendJob.StartProcess(
                    recoveryPython, (pendingCandidateStartup ? "-P -c " : "-P -S -c ") + BackendProcess.Quote(query) + " " + BackendProcess.Quote(paths.RootDirectory), paths.RootDirectory, queryLog, allowBreakaway: false))
                {
                    if (!inspection.ProcessHandle.WaitForExit(RecoveryProcessTimeoutMilliseconds))
                    {
                        throw new TimeoutException("Update recovery inspection did not finish.");
                    }
                    if (inspection.ProcessHandle.ExitCode != 0)
                    {
                        throw new InvalidOperationException("Shared update recovery inspection rejected startup. See the recovery inspection log.");
                    }
                }
            }
            finally
            {
                Environment.SetEnvironmentVariable("PYTHONPATH", previousPythonPath);
                Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE", previousBytecode);
            }
            string[] restorations = new JavaScriptSerializer().Deserialize<string[]>(File.ReadAllText(queryLog, Encoding.UTF8));
            if (restorations == null)
            {
                throw new InvalidOperationException("Update recovery inspection returned no decision.");
            }
            File.Delete(queryLog);
            if (restorations.Length == 0)
            {
                if (!pendingCandidateStartup) { CompleteTerminalRecovery(paths); }
                return null;
            }
            return RequireTransactionPath(paths, restorations[0]);
        }

        private static void RecoverAbandonedInstallationOwnership(LauncherPaths paths)
        {
            string lockRoot = Path.Combine(paths.RootDirectory, "data", "state", "locks");
            string installLock = Path.Combine(lockRoot, "soai.install.lock.d");
            string runtimeLock = Path.Combine(lockRoot, "soai.runtime.lock.d");
            if (!Directory.Exists(LauncherPaths.ToNativeFilesystemPath(installLock))
                && !Directory.Exists(LauncherPaths.ToNativeFilesystemPath(runtimeLock))) { return; }
            using (Mutex coordinator = NativeFilesystemHandles.OpenInstallerBootstrapGate(paths.RootDirectory))
            {
                List<SafeFileHandle> ancestors = NativeFilesystemHandles.RetainDirectoryAncestors(lockRoot);
                try
                {
                    ancestors.AddRange(NativeFilesystemHandles.RetainDirectoryAncestors(Path.Combine(paths.RootDirectory, "data", "locks")));
                    string manifestPath = Path.Combine(paths.RootDirectory, ".soai_install_manifest.json");
                    if (Directory.Exists(LauncherPaths.ToNativeFilesystemPath(manifestPath)))
                    { throw new InvalidOperationException("Installation identity storage is invalid; preserve its evidence for repair."); }
                    if (File.Exists(LauncherPaths.ToNativeFilesystemPath(manifestPath)))
                    {
                        if ((File.GetAttributes(LauncherPaths.ToNativeFilesystemPath(manifestPath)) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0)
                        { throw new InvalidOperationException("Installation identity storage is invalid; preserve its evidence for repair."); }
                        Dictionary<string, object> identity = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(manifestPath), Encoding.UTF8));
                        if (identity == null || !identity.ContainsKey("schema_version") || !identity.ContainsKey("product") || !identity.ContainsKey("edition")
                            || !object.Equals(identity["schema_version"], 1) || !object.Equals(identity["product"], "SoAI") || !object.Equals(identity["edition"], "soai-core"))
                        { throw new InvalidOperationException("Installation identity prevents abandoned ownership recovery; preserve its evidence for repair."); }
                    }
                    else if (!File.Exists(LauncherPaths.ToNativeFilesystemPath(Path.Combine(paths.RootDirectory, "backend", "main.py"))))
                    { throw new InvalidOperationException("Installation identity is unavailable; preserve abandoned ownership evidence for repair."); }
                    using (FileStream ownership = new FileStream(LauncherPaths.ToNativeFilesystemPath(Path.Combine(paths.RootDirectory, "data", "locks", "soai.installation.transaction.lock")), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.ReadWrite))
                    {
                        ownership.Lock(0, 1);
                        if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_PATH")))
                        {
                            NativeFilesystemHandles.RecoverAbandonedInstallLock(installLock);
                            if (Directory.Exists(LauncherPaths.ToNativeFilesystemPath(installLock)))
                            { throw new InvalidOperationException("A live installation owner prevents startup recovery. Finish its operation before retrying."); }
                        }
                        NativeFilesystemHandles.RecoverAbandonedInstallLock(runtimeLock);
                        if (Directory.Exists(LauncherPaths.ToNativeFilesystemPath(runtimeLock)))
                        { throw new InvalidOperationException("A live runtime owner prevents startup recovery. Stop the owned instance before retrying."); }
                    }
                }
                finally { foreach (SafeFileHandle ancestor in ancestors) { ancestor.Dispose(); } }
            }
        }

        public static string RequireTransactionPath(LauncherPaths paths, string transactionPath)
        {
            string fullPath = string.IsNullOrEmpty(transactionPath) ? string.Empty : Path.GetFullPath(transactionPath);
            if (!string.Equals(Path.GetDirectoryName(fullPath), paths.RootDirectory, StringComparison.OrdinalIgnoreCase)
                || !Path.GetFileName(fullPath).StartsWith(TransactionPrefix, StringComparison.Ordinal))
            {
                throw new InvalidOperationException("The interrupted update restoration target is invalid; preserve the installation for repair.");
            }
            return fullPath;
        }

        public static bool IsRestorationCommand(string[] args)
        {
            return args != null && args.Length >= 3 && string.Equals(args[0], RestorationArgument, StringComparison.Ordinal);
        }

        public static void RequestRestoration(LauncherPaths paths, string transactionPath, string[] relaunchArguments)
        {
            List<string> arguments = new List<string> { RestorationArgument, RequireTransactionPath(paths, transactionPath) };
            using (Process launcher = Process.GetCurrentProcess())
            {
                arguments.Add(launcher.Id.ToString(CultureInfo.InvariantCulture));
            }
            arguments.AddRange(relaunchArguments);
            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = NativeBackendJob.ResolveProcessPath(NativeBackendJob.ReadProcessImagePath(NativeBackendJob.GetCurrentProcess()));
            startInfo.Arguments = BackendProcess.BuildArgumentString(arguments.ToArray()).TrimStart();
            startInfo.WorkingDirectory = NativeBackendJob.ResolveProcessPath(paths.RootDirectory, true);
            startInfo.UseShellExecute = true;
            startInfo.Verb = "runas";
            try
            {
                using (Process.Start(startInfo))
                {
                }
            }
            catch (Win32Exception exception)
            {
                if (exception.NativeErrorCode == 1223)
                {
                    throw new InvalidOperationException("SoAI must restore the previous version after an interrupted update. Start SoAI again and approve the administrator prompt to continue.", exception);
                }
                throw;
            }
        }

        public static int RunRestoration(LauncherPaths paths, string[] args)
        {
            try
            {
                if (!PrivilegeState.IsElevated())
                {
                    throw new InvalidOperationException("Interrupted update restoration requires administrator access.");
                }
                string transactionPath = RequireTransactionPath(paths, args[1]);
                if (!Directory.Exists(transactionPath))
                {
                    throw new DirectoryNotFoundException("The interrupted update transaction is missing; preserve the installation for repair.");
                }
                int requestingLauncher;
                if (!int.TryParse(args[2], NumberStyles.None, CultureInfo.InvariantCulture, out requestingLauncher))
                {
                    throw new InvalidOperationException("The restoration request does not identify its launcher.");
                }
                try
                {
                    using (Process launcher = Process.GetProcessById(requestingLauncher))
                    {
                        if (!launcher.WaitForExit((int)RestorationHandoffTimeout.TotalMilliseconds))
                        {
                            throw new TimeoutException("The requesting SoAI window did not close before restoration.");
                        }
                    }
                }
                catch (ArgumentException)
                {
                }
                if (!ServiceRegistration.WaitForStopped(paths.RootDirectory, RestorationHandoffTimeout))
                {
                    throw new TimeoutException("The SoAI service did not stop before restoration.");
                }
                string[] relaunchArguments = new string[args.Length - 3];
                Array.Copy(args, 3, relaunchArguments, 0, relaunchArguments.Length);
                StartRestorationSupervisor(paths, transactionPath, relaunchArguments);
                return 0;
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
                MessageBox.Show("SoAI could not recover the interrupted update. Your recovery files have been retained. Close other SoAI windows and try again. If recovery still fails, keep the installation for repair.", "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        private static void StartRestorationSupervisor(LauncherPaths paths, string transactionPath, string[] relaunchArguments)
        {
            string recoveryScript = Path.Combine(transactionPath, "old", "backend", "app", "updater", "windows_installer_handoff.ps1");
            if (!File.Exists(recoveryScript))
            {
                throw new FileNotFoundException("The retained update recovery supervisor is missing.", recoveryScript);
            }
            string readyPath = Path.Combine(transactionPath, "launcher-recovery-" + Guid.NewGuid().ToString("N") + ".ready");
            using (Process launcher = Process.GetCurrentProcess())
            {
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe");
                startInfo.Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File " + BackendProcess.Quote(recoveryScript)
                    + " -InstallRoot " + BackendProcess.Quote(paths.RootDirectory)
                    + " -TransactionPath " + BackendProcess.Quote(transactionPath)
                    + " -ReadyPath " + BackendProcess.Quote(readyPath)
                    + " -RecoveryLauncherPid " + launcher.Id.ToString(CultureInfo.InvariantCulture)
                    + " -RecoveryLauncherStartTicks " + launcher.StartTime.ToUniversalTime().Ticks.ToString(CultureInfo.InvariantCulture);
                if (relaunchArguments.Length > 0)
                {
                    startInfo.Arguments += " -RelaunchArguments " + BackendProcess.Quote(BackendProcess.BuildArgumentString(relaunchArguments));
                }
                startInfo.WorkingDirectory = NativeBackendJob.ResolveProcessPath(paths.RootDirectory, true);
                startInfo.UseShellExecute = true;
                startInfo.Verb = "runas";
                startInfo.WindowStyle = ProcessWindowStyle.Hidden;
                using (Process supervisor = Process.Start(startInfo))
                {
                    if (supervisor == null)
                    {
                        throw new InvalidOperationException("The update recovery supervisor did not start.");
                    }
                    IntPtr supervisorHandle = supervisor.Handle;
                    Stopwatch deadline = Stopwatch.StartNew();
                    while (!supervisor.HasExited && deadline.Elapsed < TimeSpan.FromMinutes(2))
                    {
                        if (File.Exists(readyPath))
                        {
                            string acknowledgement = File.ReadAllText(readyPath, Encoding.UTF8).Trim();
                            if (supervisorHandle == IntPtr.Zero || acknowledgement != supervisor.Id.ToString(CultureInfo.InvariantCulture))
                            {
                                throw new InvalidOperationException("The recovery acknowledgement does not identify its supervisor.");
                            }
                            return;
                        }
                        Thread.Sleep(100);
                    }
                    throw new InvalidOperationException("The update recovery supervisor did not acknowledge exclusive ownership.");
                }
            }
        }
    }
}
