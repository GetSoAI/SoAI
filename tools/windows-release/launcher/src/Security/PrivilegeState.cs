// SoAI Windows launcher PrivilegeState [PrivilegeState.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Security.Principal;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal static class PrivilegeState
    {
        public static bool IsElevated()
        {
            try
            {
                WindowsIdentity identity = WindowsIdentity.GetCurrent();
                WindowsPrincipal principal = new WindowsPrincipal(identity);
                return principal.IsInRole(WindowsBuiltInRole.Administrator);
            }
            catch
            {
                return false;
            }
        }

        public static int RunElevatedConsoleCommand(string[] args, PublicStopDeadline stopDeadline)
        {
            try
            {
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = NativeBackendJob.ResolveProcessPath(NativeBackendJob.ReadProcessImagePath(NativeBackendJob.GetCurrentProcess()));
                startInfo.Arguments = stopDeadline == null ? LauncherCommand.BuildElevatedConsoleHandoffArguments(args) : stopDeadline.ElevationArguments(args);
                startInfo.WorkingDirectory = NativeBackendJob.ResolveProcessPath(AppDomain.CurrentDomain.BaseDirectory, true);
                startInfo.UseShellExecute = true;
                startInfo.Verb = "runas";
                Process process;
                if (stopDeadline == null) { process = Process.Start(startInfo); }
                else
                {
                    Task<Process> start = Task.Run(delegate { return Process.Start(startInfo); });
                    if (Task.WaitAny(new Task[] { start }, stopDeadline.RemainingMilliseconds) < 0)
                    {
                        start.ContinueWith(delegate(Task<Process> completed)
                        {
                            if (completed.IsFaulted) { AggregateException observed = completed.Exception; }
                            else if (completed.Result != null) { completed.Result.Dispose(); }
                        }, TaskScheduler.Default);
                        string reference = LauncherDiagnostics.WriteStartupFailure(LauncherPaths.FromExecutable(), new TimeoutException("Administrator launch exceeded the public stop deadline."));
                        stopDeadline.WriteFailure("SoAI stop exceeded its deadline while waiting for administrator access. Diagnostic reference: " + reference);
                        return 1;
                    }
                    process = start.GetAwaiter().GetResult();
                }
                if (process == null)
                {
                    return 1;
                }
                try
                {
                    if (stopDeadline != null && !process.WaitForExit(stopDeadline.RemainingMilliseconds))
                    {
                        string reference = LauncherDiagnostics.WriteStartupFailure(LauncherPaths.FromExecutable(), new TimeoutException("Administrator completion exceeded the public stop deadline."));
                        stopDeadline.WriteFailure("SoAI stop did not finish within its public completion budget while waiting for administrator completion. Diagnostic reference: " + reference);
                        return 1;
                    }
                    if (stopDeadline == null) { process.WaitForExit(); }
                    return process.ExitCode;
                }
                finally
                {
                    process.Dispose();
                }
            }
            catch (Win32Exception exception)
            {
                if (exception.NativeErrorCode == 1223)
                {
                    if (stopDeadline == null) { Console.Error.WriteLine("Administrator access was cancelled."); }
                    else { stopDeadline.WriteFailure("Administrator access was cancelled."); }
                    return 1;
                }
                if (stopDeadline == null) { Console.Error.WriteLine("Failed to start the administrator command: " + exception.Message); }
                else
                {
                    string reference = LauncherDiagnostics.WriteStartupFailure(LauncherPaths.FromExecutable(), exception);
                    stopDeadline.WriteFailure("Windows could not grant administrator access for stop. Check permissions and retry. Diagnostic reference: " + reference);
                }
                return 1;
            }
        }
    }
}
