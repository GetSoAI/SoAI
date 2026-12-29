// SoAI Windows launcher Program [SoAILauncher.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Runtime.CompilerServices;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string initialUserAction = InitialUserProvisioningCommand.Classify(args);
            if (initialUserAction != "none")
            {
                return InitialUserProvisioningCommand.Run(args, initialUserAction);
            }
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
            AppDomain domain = AppDomain.CurrentDomain;
            domain.SetData("APP_CONFIG_FILE", domain.SetupInformation.ApplicationName + ".config");
            PublicStopDeadline stopDeadline;
            string image;
            try
            {
                args = LauncherCommand.NormalizeCompleteInstallArguments(args);
                try { stopDeadline = PublicStopDeadline.FromCommand(ref args); }
                catch (ArgumentException)
                {
                    Console.Error.WriteLine("The Windows stop completion handoff is invalid. Retry stop from the installed launcher.");
                    return 1;
                }
                image = NativeBackendJob.ReadProcessImagePath(NativeBackendJob.GetCurrentProcess());
            }
            catch (Exception exception)
            {
                return ReportUnresolvedInstallation(args, exception);
            }
            if (SynchronousUninstall.IsCommand(image, args))
            {
                return SynchronousUninstall.Run(image, args);
            }
            if (args.Length > 0 && string.Equals(args[0], "--recover-install-lock", StringComparison.Ordinal))
            {
                try
                {
                    NativeConsole.UseStrictUtf8StandardStreams();
                    if (args.Length != 2 || !LauncherPaths.IsAbsoluteFilesystemPath(args[1]))
                    {
                        throw new ArgumentException("Install lock recovery requires one absolute lock directory.");
                    }
                    string retained = NativeFilesystemHandles.RecoverAbandonedInstallLock(args[1]);
                    if (retained != null) { Console.WriteLine(retained); }
                    return 0;
                }
                catch (Exception exception)
                {
                    Console.Error.WriteLine("Installation lock recovery failed: " + exception.Message);
                    return 1;
                }
            }
            if (UpdateProgressWindow.IsCommand(args))
            {
                return UpdateProgressWindow.Run(args);
            }
            LauncherPaths paths;
            try
            {
                paths = LauncherPaths.FromExecutable();
            }
            catch (Exception exception)
            {
                return ReportUnresolvedInstallation(args, exception);
            }
            try
            {
                NativeBackendJob.PrepareTemporaryEnvironment();
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
                Console.Error.WriteLine("SoAI cannot use the Windows temporary directory. Choose an existing temporary directory supported by this host.");
                return 1;
            }
            if (ServiceRegistration.IsGuestCommand(args))
            {
                return ServiceRegistration.RunGuestCommand(paths, args);
            }
            if (BackendService.IsCommand(args))
            {
                return BackendService.Run(paths, args);
            }
            if (ServiceRegistration.IsCommand(args))
            {
                return ServiceRegistration.Run(args);
            }
            if (UpdateRecovery.IsRestorationCommand(args))
            {
                return UpdateRecovery.RunRestoration(paths, args);
            }
            if (LauncherCommand.IsElevatedConsoleHandoff(args))
            {
                if (!PrivilegeState.IsElevated())
                {
                    return 1;
                }
                try
                {
                    return RunConsoleCommand(paths, LauncherCommand.RemoveElevatedConsoleHandoff(args), stopDeadline);
                }
                catch (Exception exception)
                {
                    if (LauncherCommand.IsInstallCommand(LauncherCommand.RemoveElevatedConsoleHandoff(args)))
                    {
                        Console.Error.WriteLine("SoAI installation preparation failed: " + exception.Message);
                    }
                    else { LauncherDiagnostics.WriteStartupFailure(paths, exception); }
                    return 1;
                }
            }
            if (LauncherCommand.IsConsoleCommand(args))
            {
                NativeConsole.AttachPreservingRedirectedStreams();
                if (LauncherCommand.RequiresAdministrator(args) && !PrivilegeState.IsElevated())
                {
                    return PrivilegeState.RunElevatedConsoleCommand(args, stopDeadline);
                }
                try
                {
                    return RunConsoleCommand(paths, args, stopDeadline);
                }
                catch (Exception ex)
                {
                    if (LauncherCommand.IsInstallCommand(args))
                    {
                        Console.Error.WriteLine("SoAI installation preparation failed: " + ex.Message);
                        return 1;
                    }
                    string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, ex);
                    Console.Error.WriteLine("SoAI launcher failed: " + ex.Message);
                    if (!string.IsNullOrWhiteSpace(diagnosticPath))
                    {
                        Console.Error.WriteLine("Full details were written to: " + diagnosticPath);
                    }
                    return 1;
                }
            }
            if (PrivilegeState.IsElevated())
            {
                if (UnelevatedLauncher.IsHandoffCommand(args))
                {
                    MessageBox.Show("SoAI could not enter the standard desktop session. Start SoAI from its desktop shortcut.", "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return 1;
                }
                return UnelevatedLauncher.TryLaunch(paths, image, args) ? 0 : 1;
            }
            try
            {
                args = UnelevatedLauncher.CompleteHandoff(args);
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
                MessageBox.Show("SoAI could not complete the standard desktop handoff.", "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            if (LauncherCommand.RemoveAfterUpdateArgument(args).Length > 0)
            {
                MessageBox.Show("SoAI does not accept start options. Its background service always starts with fixed settings. Start SoAI without options, or run soai.exe status, stop, restart, install, or version from a terminal.", "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 2;
            }
            return RunDesktop(paths, LauncherCommand.IsAfterUpdateLaunch(args));
        }

        private static int ReportUnresolvedInstallation(string[] args, Exception exception)
        {
            string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(null, exception);
            string message = "SoAI could not verify its installed program file and folder. Repair SoAI with its installer, then start it again.";
            if (!string.IsNullOrWhiteSpace(diagnosticPath))
            {
                message += " Full details were written to: " + diagnosticPath;
            }
            if (LauncherCommand.IsConsoleCommand(args))
            {
                NativeConsole.AttachPreservingRedirectedStreams();
            }
            Console.Error.WriteLine(message);
            if (!LauncherCommand.IsConsoleCommand(args) && Array.IndexOf(args, "/S") < 0)
            {
                MessageBox.Show(message, "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }

        private static int RunConsoleCommand(LauncherPaths paths, string[] args, PublicStopDeadline stopDeadline)
        {
            if (stopDeadline != null) { return stopDeadline.Stop(paths, args); }
            if (!LauncherCommand.IsInstallCommand(args)) { return BackendProcess.RunForeground(paths, args); }
            InstallationPreparation.RequireIndependentInstallTarget(paths, args);
            using (NativeFilesystemHandles.InstallationLease ownership = new NativeFilesystemHandles.InstallationLease(paths.RootDirectory, !LauncherCommand.IsInstallDepsCommand(args)))
            {
                try
                {
                    int preparationExit = InstallationPreparation.PrepareInstallRuntime(paths, args);
                    if (preparationExit != 0) { return preparationExit; }
                    if (!LauncherCommand.IsInstallDepsCommand(args))
                    {
                        if (!ownership.IsOwner) { throw new InvalidOperationException("A source installation cannot transfer borrowed ownership to its target."); }
                        ownership.Complete();
                    }
                    else
                    {
                        int exitCode = BackendProcess.RunForeground(paths, args);
                        if (exitCode != 0) { return exitCode; }
                        exitCode = InstallationPreparation.CompleteInstallation(paths, args, ownership.IsOwner);
                        if (exitCode == 0) { ownership.Complete(); }
                        return exitCode;
                    }
                }
                catch (NativeBackendJob.CleanupUnverifiedException exception)
                {
                    ownership.RetainForRecovery = true;
                    exception.InstallationOwner = ownership;
                    throw;
                }
            }
            return BackendProcess.RunForeground(paths, args);
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static int RunDesktop(LauncherPaths paths, bool afterUpdate)
        {
            try
            {
                using (DesktopLauncherInstance instance = new DesktopLauncherInstance(paths.RootDirectory))
                {
                    if (!instance.AcquireOrActivate()) { return 0; }
                    return RunOwnedDesktop(paths, afterUpdate, instance);
                }
            }
            catch (Exception exception)
            {
                string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, exception);
                string message = exception is TimeoutException
                    ? "The existing SoAI window is still closing. Wait for it to finish, then start SoAI again."
                    : exception is UnauthorizedAccessException
                        ? "Windows denied access to SoAI's desktop session. Start SoAI from its shortcut using the same Windows account."
                        : "SoAI could not initialize its desktop window. Try starting SoAI again; if it still fails, repair SoAI with its installer.";
                if (!string.IsNullOrWhiteSpace(diagnosticPath)) { message += " Details: " + diagnosticPath; }
                MessageBox.Show(message,
                    "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static int RunOwnedDesktop(LauncherPaths paths, bool afterUpdate, DesktopLauncherInstance instance)
        {
            LoopbackCertificatePolicy.Install();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (LauncherForm form = new LauncherForm(paths, afterUpdate))
            using (DesktopWindowSession session = new DesktopWindowSession(form, instance.BeginShutdown))
            {
                form.DesktopSession = session;
                instance.Attach(form, delegate { return form.CanActivateDesktop; }, session.RestoreMainWindow, delegate { form.ReleaseBackend(true); form.CloseQuietly(); });
                form.Show();
                Application.Run(session);
                return form.ExitCode;
            }
        }
    }
}
