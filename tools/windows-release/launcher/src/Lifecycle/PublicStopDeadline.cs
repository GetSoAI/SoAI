// SoAI Windows launcher PublicStopDeadline [PublicStopDeadline.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal sealed class PublicStopDeadline
    {
        private const string HandoffArgument = "--soai-stop-deadline";
        private const int FailureOutputReserveMilliseconds = 250;
        private readonly double expires;
        private readonly int waitingParent;

        internal PublicStopDeadline(double expires, int waitingParent)
        {
            this.expires = expires;
            this.waitingParent = waitingParent;
        }

        private static double Now { get { return (double)Stopwatch.GetTimestamp() / Stopwatch.Frequency; } }
        private double ActionDeadline { get { return expires - (double)FailureOutputReserveMilliseconds / 1000; } }
        internal int RemainingMilliseconds { get { return (int)Math.Max(0, Math.Min(int.MaxValue, (ActionDeadline - Now) * 1000)); } }
        internal TimeSpan Remaining { get { return TimeSpan.FromMilliseconds(RemainingMilliseconds); } }

        internal static PublicStopDeadline FromCommand(ref string[] args)
        {
            bool elevated = LauncherCommand.IsElevatedConsoleHandoff(args);
            string[] command = elevated ? LauncherCommand.RemoveElevatedConsoleHandoff(args) : args;
            if (!LauncherCommand.IsStopCommand(command)) { return null; }
            double expires = Now + 150;
            int parent = 0;
            if (command.Length > 1 && command[1] == HandoffArgument && (!elevated || command.Length != 4))
            {
                throw new ArgumentException("The Windows stop completion handoff is invalid.");
            }
            if (elevated && command.Length == 4 && command[1] == HandoffArgument)
            {
                double inherited;
                if (!double.TryParse(command[2], NumberStyles.Float, CultureInfo.InvariantCulture, out inherited)
                    || double.IsNaN(inherited) || double.IsInfinity(inherited)
                    || !int.TryParse(command[3], NumberStyles.None, CultureInfo.InvariantCulture, out parent) || parent <= 0)
                {
                    throw new ArgumentException("The Windows stop completion handoff is invalid.");
                }
                expires = Math.Min(expires, inherited);
                args = new string[] { args[0], command[0] };
            }
            return new PublicStopDeadline(expires, parent);
        }

        internal string ElevationArguments(string[] args)
        {
            return LauncherCommand.BuildElevatedConsoleHandoffArguments(args)
                + " " + HandoffArgument + " " + expires.ToString("R", CultureInfo.InvariantCulture)
                + " " + Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture);
        }

        internal void WriteFailure(string message)
        {
            Task output = Task.Run(delegate { Console.Error.WriteLine(message); });
            output.ContinueWith(delegate(Task completed) { AggregateException observed = completed.Exception; },
                CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted, TaskScheduler.Default);
            Task.WaitAny(new Task[] { output }, (int)Math.Max(0, Math.Min(int.MaxValue, (expires - Now) * 1000)));
        }

        internal int Stop(LauncherPaths paths, string[] args)
        {
            string phase = "verifying launcher ownership";
            List<Process> launchers = new List<Process>();
            Process waitingOwner = null;
            Mutex ownership = null;
            try
            {
                bool created;
                ownership = new Mutex(false, "Global\\SoAI.PublicStop." + LauncherPaths.StableRootIdentity(paths.RootDirectory), out created);
                if (!created) { throw new InvalidOperationException("Another public SoAI stop operation is active for this installation. Wait for its result before retrying."); }
                string launcherPath = Path.Combine(paths.RootDirectory, "soai.exe");
                int current = Process.GetCurrentProcess().Id;
                if (waitingParent != 0)
                {
                    waitingOwner = Process.GetProcessById(waitingParent);
                    if (waitingOwner.HasExited
                        || !string.Equals(NativeBackendJob.ReadProcessImagePath(waitingOwner.Handle), launcherPath, StringComparison.OrdinalIgnoreCase)
                        || waitingOwner.StartTime.ToUniversalTime() > Process.GetCurrentProcess().StartTime.ToUniversalTime())
                    {
                        throw new InvalidOperationException("The public stop owner could not be verified. Retry stop from the installed launcher.");
                    }
                }
                foreach (Process process in Process.GetProcessesByName("soai"))
                {
                    bool retained = false;
                    try
                    {
                        if (process.Id == current || process.Id == waitingParent || process.HasExited) { continue; }
                        if (string.Equals(NativeBackendJob.ReadProcessImagePath(process.Handle), launcherPath, StringComparison.OrdinalIgnoreCase))
                        {
                            launchers.Add(process);
                            retained = true;
                        }
                    }
                    finally { if (!retained) { process.Dispose(); } }
                }
                if (RemainingMilliseconds == 0) { throw new TimeoutException(); }
                phase = "publishing the SoAI service completion deadline";
                ServiceRegistration.PublishStopDeadline(paths, ActionDeadline);
                phase = "waiting for the backend stop control and its output";
                BackendProcess.ConfigureBackendEnvironment(paths);
                Environment.SetEnvironmentVariable("SOAI_WINDOWS_STOP_DEADLINE_SECONDS", ActionDeadline.ToString("R", CultureInfo.InvariantCulture));
                string python = NativeBackendJob.ResolveProcessPath(paths.ResolveStopPythonExecutable(), preserveExecutableNamespace: true);
                BackendProcess.RequireBackendMain(paths);
                using (NativeBackendJob control = NativeBackendJob.StartConsoleProcess(python,
                    "-P -m app.cli.entrypoint" + BackendProcess.BuildArgumentString(args), paths.RootDirectory))
                {
                    try
                    {
                        if (!control.ProcessHandle.WaitForExit(RemainingMilliseconds)) { throw new TimeoutException(); }
                        int result = control.ExitCode;
                        while (control.HasActiveProcesses())
                        {
                            if (RemainingMilliseconds == 0) { throw new TimeoutException(); }
                            Thread.Sleep(Math.Min(25, RemainingMilliseconds));
                        }
                        if (result != 0) { throw new InvalidOperationException("Backend termination was not verified."); }
                    }
                    finally { control.CancelControl(); }
                }
                phase = "waiting for the SoAI service to settle";
                Task<bool> settlement = Task.Run(delegate { return ServiceRegistration.Stop(paths.RootDirectory, Remaining); });
                if (!settlement.Wait(RemainingMilliseconds))
                {
                    settlement.ContinueWith(delegate(Task<bool> completed) { AggregateException observed = completed.Exception; },
                        CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted, TaskScheduler.Default);
                    throw new TimeoutException();
                }
                if (!settlement.GetAwaiter().GetResult()) { throw new TimeoutException(); }
                ServiceRegistration.RequireSuccessfulStop(paths.RootDirectory);
                phase = "waiting for SoAI launcher acknowledgement";
                foreach (Process launcher in launchers)
                {
                    if (!launcher.HasExited
                        && !DesktopLauncherInstance.TryRequestStop(paths.RootDirectory, launcher)
                        && !launcher.WaitForExit(RemainingMilliseconds))
                    {
                        throw new InvalidOperationException("A SoAI command is still running. Let it finish, then retry stop.");
                    }
                }
                foreach (Process launcher in launchers)
                {
                    if (!launcher.WaitForExit(RemainingMilliseconds)) { throw new TimeoutException(); }
                }
                phase = "verifying that no SoAI launcher or service process remains";
                foreach (Process process in Process.GetProcessesByName("soai"))
                {
                    using (process)
                    {
                        if (process.Id == current || process.Id == waitingParent || process.HasExited) { continue; }
                        if (string.Equals(NativeBackendJob.ReadProcessImagePath(process.Handle), launcherPath, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidOperationException("A SoAI launcher or service process remains. Close its window and retry stop.");
                        }
                    }
                }
                if (RemainingMilliseconds == 0) { throw new TimeoutException(); }
                ServiceRegistration.ClearStopDeadline(paths.RootDirectory, ActionDeadline);
                return 0;
            }
            catch (Exception exception)
            {
                string cause = exception is TimeoutException ? "The remaining public stop completion budget expired."
                    : exception is UnauthorizedAccessException || (exception is Win32Exception && ((Win32Exception)exception).NativeErrorCode == 5)
                        ? "Windows denied access to the required process or service."
                        : exception is InvalidOperationException ? exception.Message : "Windows could not verify shutdown.";
                string reference = LauncherDiagnostics.WriteStartupFailure(paths,
                    new InvalidOperationException("Stop failed while " + phase + ". " + cause, exception));
                WriteFailure("SoAI stop did not complete while " + phase + ". " + cause
                    + " Recovery evidence was retained. Inspect the SoAI logs and retry stop. Diagnostic reference: " + reference);
                return 1;
            }
            finally
            {
                Environment.SetEnvironmentVariable("SOAI_WINDOWS_STOP_DEADLINE_SECONDS", null);
                foreach (Process launcher in launchers) { launcher.Dispose(); }
                if (waitingOwner != null) { waitingOwner.Dispose(); }
                if (ownership != null) { ownership.Dispose(); }
            }
        }
    }
}
