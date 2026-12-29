// SoAI Windows launcher BackendService [BackendService.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal sealed class BackendService : System.ServiceProcess.ServiceBase
    {
        private const string PipeSecurity = "D:P(A;;GA;;;SY)(A;;0x12019b;;;IU)";
        private const string DiagnosticsLocation = "Service diagnostics are in soai-service.log in the SoAI data\\logs folder.";
        private const uint PIPE_ACCESS_DUPLEX = 0x00000003;
        private const uint FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000;
        private const uint FILE_FLAG_OVERLAPPED = 0x40000000;
        private const uint PIPE_REJECT_REMOTE_CLIENTS = 0x00000008;
        private const uint PIPE_UNLIMITED_INSTANCES = 255;
        private static readonly string[] BackendArguments = new string[] { "start", "--start-no-browser" };
        private static readonly TimeSpan BackendStartupTimeout = TimeSpan.FromMinutes(20);
        private static readonly TimeSpan BackendStopTimeout = TimeSpan.FromSeconds(150);
        private static readonly TimeSpan SystemShutdownStopTimeout = TimeSpan.FromSeconds(15);
        private static readonly TimeSpan SupervisionInterval = TimeSpan.FromSeconds(1);
        private readonly LauncherPaths paths;
        private readonly object sync = new object();
        private readonly List<BackendServiceConnection> connections = new List<BackendServiceConnection>();
        private readonly CancellationTokenSource stopping = new CancellationTokenSource();
        private TextWriter log;
        private BackendServiceConnection owner;
        private NativeBackendJob backend;
        private CancellationTokenSource startupCancellation;
        private Task startupWork;
        private string startupStatus;
        private bool backendReady;
        private bool backendAdopted;
        private bool backendOwned;
        private bool backendStopping;
        private bool stopScheduled;
        private int backendTerminationExitCode;

        private BackendService(LauncherPaths paths)
        {
            this.paths = paths;
            ServiceName = ServiceRegistration.ServiceName(paths.RootDirectory);
            AutoLog = false;
            CanStop = true;
            CanShutdown = true;
            CanPauseAndContinue = false;
        }

        public static bool IsCommand(string[] args)
        {
            return args != null && args.Length >= 1 && string.Equals(args[0], ServiceRegistration.ServiceArgument, StringComparison.Ordinal);
        }

        public static int Run(LauncherPaths paths, string[] args)
        {
            if (args.Length != 1)
            {
                return 2;
            }
            using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
            {
                if (!identity.IsSystem)
                {
                    return 1;
                }
            }
            using (BackendService service = new BackendService(paths))
            {
                System.ServiceProcess.ServiceBase.Run(service);
            }
            return 0;
        }

        protected override void OnStart(string[] args)
        {
            if (args != null && args.Length != 0)
            {
                ExitCode = 87;
                throw new ArgumentException("The SoAI service does not accept start parameters.");
            }
            string logPath = LauncherDiagnostics.ServiceLogPath(paths);
            Directory.CreateDirectory(Path.GetDirectoryName(logPath));
            StreamWriter logWriter = new StreamWriter(new FileStream(logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete), new UTF8Encoding(false));
            logWriter.AutoFlush = true;
            log = TextWriter.Synchronized(logWriter);
            Console.SetOut(log);
            Console.SetError(log);
            Log("The SoAI service started for " + paths.RootDirectory + ".");
            NamedPipeServerStream firstPipe = CreatePipe(true);
            Task.Run(new Func<Task>(delegate { return ListenAsync(firstPipe); }));
            Task.Run(new Func<Task>(SuperviseAsync));
            lock (sync)
            {
                BeginStartup();
            }
        }

        protected override void OnStop()
        {
            Shutdown(BackendStopTimeout);
        }

        protected override void OnShutdown()
        {
            Shutdown(SystemShutdownStopTimeout);
        }

        private void Log(string message)
        {
            TextWriter writer = log;
            if (writer != null)
            {
                writer.WriteLine(DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture) + " " + message);
            }
        }

        private NamedPipeServerStream CreatePipe(bool firstInstance)
        {
            using (NativeSecurityDescriptor descriptor = new NativeSecurityDescriptor(PipeSecurity))
            {
                PIPE_SECURITY_ATTRIBUTES attributes = new PIPE_SECURITY_ATTRIBUTES();
                attributes.Length = Marshal.SizeOf(typeof(PIPE_SECURITY_ATTRIBUTES));
                attributes.SecurityDescriptor = descriptor.Handle;
                SafePipeHandle handle = CreateNamedPipe(
                    "\\\\.\\pipe\\" + ServiceRegistration.PipeName(paths),
                    PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | (firstInstance ? FILE_FLAG_FIRST_PIPE_INSTANCE : 0),
                    PIPE_REJECT_REMOTE_CLIENTS,
                    PIPE_UNLIMITED_INSTANCES,
                    4096,
                    4096,
                    0,
                    ref attributes);
                if (handle.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    handle.Dispose();
                    throw new Win32Exception(error, firstInstance
                        ? "Another process already owns the SoAI service channel."
                        : "The SoAI service channel could not accept another window.");
                }
                return new NamedPipeServerStream(PipeDirection.InOut, true, false, handle);
            }
        }

        private async Task ListenAsync(NamedPipeServerStream pipe)
        {
            while (true)
            {
                try
                {
                    await pipe.WaitForConnectionAsync(stopping.Token);
                }
                catch (OperationCanceledException)
                {
                    pipe.Dispose();
                    return;
                }
                catch (IOException exception)
                {
                    pipe.Dispose();
                    if (stopping.IsCancellationRequested)
                    {
                        return;
                    }
                    Log("A SoAI window connection failed: " + exception.Message);
                    pipe = null;
                }
                if (pipe != null)
                {
                    Accept(new BackendServiceConnection(pipe));
                }
                try
                {
                    pipe = CreatePipe(false);
                }
                catch (Exception exception)
                {
                    Log("The SoAI service stopped accepting windows: " + exception);
                    ExitCode = 1;
                    ScheduleStop();
                    return;
                }
            }
        }

        private void Accept(BackendServiceConnection connection)
        {
            lock (sync)
            {
                if (stopScheduled)
                {
                    connection.Close();
                    return;
                }
                connections.Add(connection);
                if (backendReady)
                {
                    connection.Send("READY");
                }
                else
                {
                    BeginStartup();
                    connection.Send("STATUS\t" + (startupStatus ?? "waitingForStop"));
                }
            }
            Task.Run(new Func<Task>(delegate { return ServeAsync(connection); }));
        }

        private async Task ServeAsync(BackendServiceConnection connection)
        {
            string ending = null;
            try
            {
                while (true)
                {
                    string message = await connection.ReadMessageAsync();
                    if (!string.Equals(message, "COMMIT", StringComparison.Ordinal))
                    {
                        ending = message;
                        break;
                    }
                    lock (sync)
                    {
                        if (!connection.ReadySent || connection.Committed || !backendReady)
                        {
                            break;
                        }
                        connection.Committed = true;
                        if (owner == null)
                        {
                            owner = connection;
                            backendOwned = true;
                        }
                        connection.Send("COMMITTED");
                    }
                }
            }
            catch (IOException)
            {
            }
            catch (ObjectDisposedException)
            {
            }
            catch (InvalidDataException exception)
            {
                Log(exception.Message);
            }
            EndConnection(connection, ending);
        }

        private void EndConnection(BackendServiceConnection connection, string ending)
        {
            bool stopBackend = false;
            NativeBackendJob job = null;
            CancellationTokenSource abandonedStartup = null;
            lock (sync)
            {
                if (!connections.Remove(connection))
                {
                    return;
                }
                bool released = string.Equals(ending, "RELEASE", StringComparison.Ordinal);
                if (ReferenceEquals(owner, connection))
                {
                    owner = null;
                    stopBackend = !released;
                }
                else if (owner == null && connections.Count == 0 && !released)
                {
                    if (startupStatus != null)
                    {
                        abandonedStartup = startupCancellation;
                    }
                    else
                    {
                        stopBackend = backendReady && backend != null && !backendOwned;
                    }
                }
                if (stopBackend)
                {
                    backendStopping = true;
                    backendReady = false;
                    job = backend;
                    if (job != null) { job.Commit(); }
                    backend = null;
                }
            }
            connection.Close();
            if (abandonedStartup != null)
            {
                abandonedStartup.Cancel();
            }
            if (stopBackend)
            {
                Stopwatch stopClock = Stopwatch.StartNew();
                TimeSpan remaining;
                try { remaining = ServiceRegistration.ReadStopTimeout(paths.RootDirectory, BackendStopTimeout); }
                catch (Exception exception)
                {
                    Log("The public stop deadline could not be verified: " + exception);
                    remaining = TimeSpan.Zero;
                }
                bool completed = StopBackend(remaining - stopClock.Elapsed);
                if (job != null)
                {
                    completed = completed && WaitForBackendExit(job, remaining - stopClock.Elapsed);
                    if (job.HasExited && job.ExitCode != 0) { completed = false; }
                    if (completed) { DisposeQuietly(job); }
                }
                lock (sync)
                {
                    backendStopping = false;
                    backendTerminationExitCode = completed ? 0 : 1460;
                    if (completed)
                    {
                        backendAdopted = false;
                        ResumeWaitingStartup();
                    }
                    else
                    {
                        backend = job;
                        Log("SoAI shutdown is incomplete; backend ownership and recovery evidence were retained.");
                    }
                }
            }
            EvaluateLifetime();
        }

        private void ResumeWaitingStartup()
        {
            foreach (BackendServiceConnection connection in connections)
            {
                if (!connection.ReadySent)
                {
                    BeginStartup();
                    return;
                }
            }
        }

        private void BeginStartup()
        {
            if (stopScheduled || startupStatus != null || backendReady || backendStopping || backend != null)
            {
                return;
            }
            startupStatus = "preparing";
            startupCancellation = new CancellationTokenSource();
            CancellationToken token = startupCancellation.Token;
            startupWork = Task.Run(new Func<Task>(delegate { return StartBackendAsync(token); }));
        }

        private void UpdateStatus(string status)
        {
            lock (sync)
            {
                if (startupStatus == null || string.Equals(startupStatus, status, StringComparison.Ordinal))
                {
                    return;
                }
                startupStatus = status;
                foreach (BackendServiceConnection connection in connections)
                {
                    if (!connection.ReadySent)
                    {
                        connection.Send("STATUS\t" + status);
                    }
                }
            }
        }

        private async Task StartBackendAsync(CancellationToken token)
        {
            try
            {
                EndpointInfo existing = await DiscoveryProbe.WaitForEndpointAsync(TimeSpan.FromMilliseconds(250), TimeSpan.FromSeconds(2), CancellationToken.None);
                if (existing != null && await HealthProbe.WaitForReadyAsync(existing, TimeSpan.FromMilliseconds(250), TimeSpan.FromSeconds(2), CancellationToken.None))
                {
                    SecureInstallation(true);
                    Log("Using the SoAI instance that is already running.");
                    CompleteStartup(null);
                    return;
                }
                string restoration = UpdateRecovery.InspectRequiredRestoration(paths);
                if (restoration != null)
                {
                    RequireRestoration(restoration);
                    return;
                }
                SecureInstallation(false);
                if (token.IsCancellationRequested)
                {
                    FailStartup("SoAI startup was cancelled.");
                    return;
                }
                UpdateStatus("starting");
                NativeBackendJob job = NativeBackendJob.Start(paths, BackendArguments);
                lock (sync)
                {
                    backend = job;
                    backendOwned = false;
                    if (stopScheduled)
                    {
                        job.Commit();
                        return;
                    }
                }
                Log("Started the SoAI backend process " + job.ProcessHandle.Id.ToString(CultureInfo.InvariantCulture) + ".");
                Stopwatch readinessClock = Stopwatch.StartNew();
                NativeImageAllowance readiness = await Task.Run(delegate { return paths.ManagedRuntimeReadinessAllowance(BackendStartupTimeout); });
                Log("Backend readiness allowance is " + readiness.WholeSeconds.ToString(CultureInfo.InvariantCulture) + " seconds for " + readiness.ImageCount.ToString(CultureInfo.InvariantCulture) + " managed native image candidates" + (readiness.InventoryComplete ? "." : "; the image inventory was incomplete."));
                while (readinessClock.Elapsed < readiness.Duration)
                {
                    if (token.IsCancellationRequested)
                    {
                        FailStartup("SoAI startup was cancelled.");
                        return;
                    }
                    if (job.HasExited && (job.ExitCode != 0 || !job.HasActiveProcesses()))
                    {
                        WriteBackendExitFailure(job.ExitCode);
                        FailStartup("SoAI stopped before it became ready with backend exit code " + job.ExitCode.ToString(CultureInfo.InvariantCulture) + ". " + DiagnosticsLocation);
                        return;
                    }
                    EndpointInfo endpoint = await DiscoveryProbe.TryResolveAsync(CancellationToken.None);
                    if (endpoint != null && await HealthProbe.IsReadyAsync(endpoint, CancellationToken.None))
                    {
                        SecureInstallation(true);
                        CompleteStartup(job);
                        return;
                    }
                    UpdateStatus("waitingForReady");
                    await Task.Delay(500);
                }
                FailStartup(readiness.DescribeTimeout("SoAI") + " " + DiagnosticsLocation);
            }
            catch (InstallationSecurityRequiredException exception)
            {
                Log("SoAI startup failed: " + exception);
                FailStartup(exception.Message + " " + DiagnosticsLocation);
            }
            catch (Exception exception)
            {
                Log("SoAI startup failed: " + exception);
                FailStartup("SoAI could not start. " + DiagnosticsLocation);
            }
        }

        private void SecureInstallation(bool requireCompletion)
        {
            if (InstallationSecurity.IsSecured(paths.RootDirectory))
            {
                return;
            }
            UpdateStatus("securing");
            Log("Securing the SoAI installation folder.");
            int securityExitCode = InstallationPreparation.SecureInstallation(paths, false);
            if (securityExitCode != 0)
            {
                throw new InvalidOperationException("Securing the SoAI installation folder failed with exit code " + securityExitCode.ToString(CultureInfo.InvariantCulture) + ".");
            }
            if (requireCompletion && !InstallationSecurity.IsSecured(paths.RootDirectory))
            {
                throw new InstallationSecurityRequiredException();
            }
        }

        private void CompleteStartup(NativeBackendJob job)
        {
            lock (sync)
            {
                startupStatus = null;
                startupCancellation = null;
                backendReady = true;
                backendAdopted = job == null;
                backendTerminationExitCode = 0;
                foreach (BackendServiceConnection connection in connections)
                {
                    if (!connection.ReadySent)
                    {
                        connection.Send("READY");
                    }
                }
            }
            Log("SoAI is ready.");
            EvaluateLifetime();
        }

        private void FailStartup(string message)
        {
            NativeBackendJob job;
            List<BackendServiceConnection> waiting = new List<BackendServiceConnection>();
            lock (sync)
            {
                if (stopScheduled) { return; }
                job = backend;
                backend = null;
                startupStatus = null;
                startupCancellation = null;
                backendReady = false;
                foreach (BackendServiceConnection connection in connections)
                {
                    if (!connection.ReadySent)
                    {
                        connection.Send("ERROR\t" + message);
                        waiting.Add(connection);
                    }
                }
                foreach (BackendServiceConnection connection in waiting)
                {
                    connections.Remove(connection);
                }
            }
            foreach (BackendServiceConnection connection in waiting)
            {
                connection.Close();
            }
            Log(message);
            if (job != null)
            {
                DisposeQuietly(job);
            }
            EvaluateLifetime();
        }

        private void RequireRestoration(string transactionPath)
        {
            BackendServiceConnection[] waiting;
            lock (sync)
            {
                startupStatus = null;
                startupCancellation = null;
                waiting = connections.ToArray();
                connections.Clear();
                foreach (BackendServiceConnection connection in waiting)
                {
                    if (!connection.ReadySent)
                    {
                        connection.Send("RESTORE\t" + transactionPath);
                    }
                }
            }
            foreach (BackendServiceConnection connection in waiting)
            {
                connection.Close();
            }
            Log("The interrupted update in " + transactionPath + " requires restoration; the service is stopping.");
            ScheduleStop();
        }

        private async Task SuperviseAsync()
        {
            while (true)
            {
                try
                {
                    await Task.Delay(SupervisionInterval, stopping.Token);
                }
                catch (OperationCanceledException)
                {
                    return;
                }
                NativeBackendJob finished = null;
                List<BackendServiceConnection> failedSessions = null;
                lock (sync)
                {
                    if (backend != null && startupStatus == null && !backend.HasActiveProcesses())
                    {
                        finished = backend;
                        backendTerminationExitCode = finished.HasExited ? finished.ExitCode : -1;
                        backend = null;
                        backendReady = false;
                        owner = null;
                        if (backendTerminationExitCode != 0)
                        {
                            failedSessions = connections.FindAll(connection => connection.ReadySent);
                            connections.RemoveAll(connection => connection.ReadySent);
                        }
                        ResumeWaitingStartup();
                    }
                }
                if (finished != null)
                {
                    Log("The SoAI backend has no remaining processes.");
                    DisposeQuietly(finished);
                    if (failedSessions != null)
                    {
                        foreach (BackendServiceConnection connection in failedSessions)
                        {
                            connection.Send("BACKEND_FAILED");
                            connection.Close();
                        }
                    }
                }
                EvaluateLifetime();
            }
        }

        private void EvaluateLifetime()
        {
            lock (sync)
            {
                if (stopScheduled || startupStatus != null || backendStopping || backend != null || connections.Count > 0)
                {
                    return;
                }
                ScheduleStop();
            }
            Log("No SoAI window or backend remains; the service is stopping.");
        }

        private void ScheduleStop()
        {
            lock (sync)
            {
                if (stopScheduled)
                {
                    return;
                }
                stopScheduled = true;
            }
            ThreadPool.QueueUserWorkItem(delegate { Stop(); });
        }

        private bool StopBackend(TimeSpan timeout)
        {
            Stopwatch controlClock = Stopwatch.StartNew();
            Log("Stopping SoAI.");
            if (timeout <= TimeSpan.Zero) { Log("The public stop deadline was exhausted before service control. Recovery evidence was retained."); return false; }
            try
            {
                using (NativeBackendJob command = NativeBackendJob.StartServiceStop(paths, timeout))
                {
                    try
                    {
                        if (!command.ProcessHandle.WaitForExit((int)Math.Max(0, (timeout - controlClock.Elapsed).TotalMilliseconds)))
                        {
                            Log("The SoAI stop control exceeded its deadline. Recovery evidence was retained.");
                            return false;
                        }
                        return command.ExitCode == 0;
                    }
                    finally { command.CancelControl(); }
                }
            }
            catch (Exception exception)
            {
                Log("The SoAI stop command failed: " + exception);
                return false;
            }
        }

        private void Shutdown(TimeSpan stopTimeout)
        {
            Stopwatch stopClock = Stopwatch.StartNew();
            try { stopTimeout = ServiceRegistration.ReadStopTimeout(paths.RootDirectory, stopTimeout); }
            catch (Exception exception)
            {
                Log("The public stop deadline could not be verified: " + exception);
                stopTimeout = TimeSpan.Zero;
            }
            RequestAdditionalTime(Math.Max(1, (int)stopTimeout.TotalMilliseconds));
            NativeBackendJob job;
            bool running;
            BackendServiceConnection[] open;
            CancellationTokenSource startup;
            Task pendingStartup;
            lock (sync)
            {
                bool stoppedByWindowsOrOwner = !stopScheduled || owner != null;
                stopScheduled = true;
                job = backend;
                if (job != null) { job.Commit(); }
                backend = null;
                running = !backendStopping && ((backendAdopted && stoppedByWindowsOrOwner) || (job != null && job.HasActiveProcesses()));
                startup = startupCancellation;
                pendingStartup = startupWork;
                open = connections.ToArray();
                connections.Clear();
                owner = null;
                startupStatus = null;
                startupCancellation = null;
                backendReady = false;
                backendAdopted = false;
            }
            stopping.Cancel();
            if (startup != null) { startup.Cancel(); }
            foreach (BackendServiceConnection connection in open) { connection.Close(); }
            bool startupSettled = pendingStartup == null || pendingStartup.IsCompleted;
            if (!startupSettled)
            {
                try { startupSettled = pendingStartup.Wait((int)Math.Max(0, (stopTimeout - stopClock.Elapsed).TotalMilliseconds)); }
                catch (AggregateException) { startupSettled = pendingStartup.IsCanceled; }
            }
            if (pendingStartup != null && pendingStartup.IsFaulted)
            {
                Log("Startup failed during shutdown: " + pendingStartup.Exception);
                startupSettled = false;
            }
            lock (sync)
            {
                if (job == null && backend != null)
                {
                    job = backend;
                    job.Commit();
                    backend = null;
                    running = job.HasActiveProcesses();
                }
            }
            bool completed = (!running || StopBackend(stopTimeout - stopClock.Elapsed)) && startupSettled;
            if (job != null && job.HasExited && job.ExitCode != 0) { completed = false; }
            if (job != null)
            {
                completed = WaitForBackendExit(job, stopTimeout - stopClock.Elapsed) && completed;
                if (!completed) { job.Commit(); }
                DisposeQuietly(job);
            }
            while (stopClock.Elapsed < stopTimeout)
            {
                lock (sync) { if (!backendStopping) { break; } }
                Thread.Sleep(25);
            }
            lock (sync) { completed = completed && !backendStopping && backendTerminationExitCode == 0; }
            if (!completed)
            {
                ExitCode = 1460;
                Log("The SoAI service shutdown is incomplete. Backend finalizers and recovery evidence were retained.");
                return;
            }
            Log("The SoAI service stopped.");
        }

        private static bool WaitForBackendExit(NativeBackendJob job, TimeSpan remaining)
        {
            Stopwatch elapsed = Stopwatch.StartNew();
            while (job.HasActiveProcesses())
            {
                if (elapsed.Elapsed >= remaining) { return false; }
                Thread.Sleep(25);
            }
            return true;
        }

        private void DisposeQuietly(NativeBackendJob job)
        {
            try
            {
                job.Dispose();
            }
            catch (Exception exception)
            {
                Log("SoAI backend processes could not be stopped: " + exception);
            }
        }

        private void WriteBackendExitFailure(int exitCode)
        {
            string backendLogPath = Path.Combine(paths.RootDirectory, "data", "logs", "soai-launcher.log");
            Log("The SoAI backend exited with code " + exitCode.ToString(CultureInfo.InvariantCulture) + " before it became ready. Recent output from " + backendLogPath + ":" + Environment.NewLine + LauncherDiagnostics.ReadLogTail(backendLogPath));
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PIPE_SECURITY_ATTRIBUTES
        {
            public int Length;
            public IntPtr SecurityDescriptor;
            public bool InheritHandle;
        }

        [DllImport("kernel32.dll", EntryPoint = "CreateNamedPipeW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern SafePipeHandle CreateNamedPipe(string name, uint openMode, uint pipeMode, uint maximumInstances, uint outBufferSize, uint inBufferSize, uint defaultTimeout, ref PIPE_SECURITY_ATTRIBUTES securityAttributes);
    }
}
