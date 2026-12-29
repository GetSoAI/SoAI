// SoAI Windows launcher BackendServiceSession [BackendServiceSession.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal sealed class BackendServiceSession : IDisposable
    {
        private static readonly TimeSpan ConnectionTimeout = TimeSpan.FromMinutes(2);
        private static readonly TimeSpan EndpointConfirmationTimeout = TimeSpan.FromSeconds(60);
        private static readonly TimeSpan MessageTimeout = TimeSpan.FromSeconds(10);
        private const string DiagnosticsLocation = "Service diagnostics are in soai-service.log in the SoAI data\\logs folder.";
        private readonly NamedPipeClientStream pipe;
        private readonly StreamReader reader;
        private readonly StreamWriter writer;
        private string pendingMessage;
        private bool ready;
        private bool released;

        private BackendServiceSession(NamedPipeClientStream pipe, StreamReader reader, StreamWriter writer, string firstMessage)
        {
            this.pipe = pipe;
            this.reader = reader;
            this.writer = writer;
            this.pendingMessage = firstMessage;
        }

        public static async Task<BackendServiceSession> OpenAsync(LauncherPaths paths, CancellationToken token)
        {
            Stopwatch elapsed = Stopwatch.StartNew();
            bool startRequested = false;
            while (true)
            {
                token.ThrowIfCancellationRequested();
                int serviceProcessId = ServiceRegistration.EnsureRunning(paths, ref startRequested);
                if (serviceProcessId != 0)
                {
                    BackendServiceSession session = await TryConnectAsync(paths, serviceProcessId, token);
                    if (session != null)
                    {
                        return session;
                    }
                }
                if (elapsed.Elapsed >= ConnectionTimeout)
                {
                    throw new TimeoutException("The SoAI background service did not accept this window within 2 minutes. Restart Windows, then start SoAI again. " + DiagnosticsLocation);
                }
                await Task.Delay(250, token);
            }
        }

        private static async Task<BackendServiceSession> TryConnectAsync(LauncherPaths paths, int serviceProcessId, CancellationToken token)
        {
            NamedPipeClientStream pipe = new NamedPipeClientStream(
                ".",
                ServiceRegistration.PipeName(paths),
                PipeAccessRights.ReadData | PipeAccessRights.WriteData | PipeAccessRights.ReadAttributes,
                PipeOptions.Asynchronous,
                TokenImpersonationLevel.Identification,
                HandleInheritability.None);
            bool connected = false;
            try
            {
                try
                {
                    await pipe.ConnectAsync(2000, token);
                }
                catch (TimeoutException)
                {
                    return null;
                }
                catch (IOException)
                {
                    return null;
                }
                catch (UnauthorizedAccessException exception)
                {
                    throw new InvalidOperationException("This Windows account cannot use the SoAI background service. Sign in to Windows interactively, then start SoAI again.", exception);
                }
                uint serverProcessId;
                if (!GetNamedPipeServerProcessId(pipe.SafePipeHandle, out serverProcessId))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "SoAI could not identify its background service.");
                }
                int runningProcessId = ServiceRegistration.QueryRunningProcessId(paths);
                if (runningProcessId == 0)
                {
                    return null;
                }
                if (serverProcessId != (uint)runningProcessId || runningProcessId != serviceProcessId)
                {
                    throw new InvalidOperationException("SoAI could not verify its background service. Restart Windows, then start SoAI again.");
                }
                StreamReader reader = new StreamReader(pipe, new UTF8Encoding(false), false, 1024, true);
                StreamWriter writer = new StreamWriter(pipe, new UTF8Encoding(false), 1024, true);
                writer.AutoFlush = true;
                Task<string> greetingRead = reader.ReadLineAsync();
                Task greetingCompleted = await Task.WhenAny(greetingRead, Task.Delay(MessageTimeout, token));
                if (greetingCompleted != greetingRead)
                {
                    token.ThrowIfCancellationRequested();
                    throw new TimeoutException("The SoAI background service did not answer within 10 seconds. " + DiagnosticsLocation);
                }
                string greeting;
                try
                {
                    greeting = await greetingRead;
                }
                catch (IOException)
                {
                    greeting = null;
                }
                if (greeting == null)
                {
                    return null;
                }
                connected = true;
                return new BackendServiceSession(pipe, reader, writer, greeting);
            }
            finally
            {
                if (!connected)
                {
                    pipe.Dispose();
                }
            }
        }

        public async Task<EndpointInfo> WaitForReadyAsync(SplashView splash, NativeImageAllowance readiness, CancellationToken token)
        {
            Stopwatch elapsed = Stopwatch.StartNew();
            TimeSpan timeout = readiness.Duration + MessageTimeout;
            Task<string> pendingRead = null;
            try
            {
                while (elapsed.Elapsed < timeout)
                {
                    token.ThrowIfCancellationRequested();
                    string message;
                    if (pendingMessage != null)
                    {
                        message = pendingMessage;
                        pendingMessage = null;
                    }
                    else
                    {
                        if (pendingRead == null)
                        {
                            pendingRead = reader.ReadLineAsync();
                        }
                        Task completed = await Task.WhenAny(pendingRead, Task.Delay(500, token));
                        if (completed != pendingRead)
                        {
                            continue;
                        }
                        try
                        {
                            message = await pendingRead;
                        }
                        catch (IOException)
                        {
                            message = null;
                        }
                        pendingRead = null;
                    }
                    if (message == null)
                    {
                        throw new InvalidOperationException("The SoAI background service stopped before SoAI became ready. " + DiagnosticsLocation);
                    }
                    if (message.StartsWith("STATUS\t", StringComparison.Ordinal))
                    {
                        splash.SetStatus(SplashMessage.ServiceStep(message.Substring(7)));
                    }
                    else if (string.Equals(message, "READY", StringComparison.Ordinal))
                    {
                        return await CommitAsync(splash, token);
                    }
                    else if (message.StartsWith("ERROR\t", StringComparison.Ordinal))
                    {
                        throw new InvalidOperationException(message.Substring(6));
                    }
                    else if (message.StartsWith("RESTORE\t", StringComparison.Ordinal))
                    {
                        throw new UpdateRestorationRequiredException(message.Substring(8));
                    }
                    else
                    {
                        throw new InvalidOperationException("The SoAI background service sent an unexpected message.");
                    }
                }
                throw new TimeoutException(readiness.DescribeTimeout("SoAI") + " " + DiagnosticsLocation);
            }
            catch
            {
                TryCancel();
                throw;
            }
        }

        private async Task<EndpointInfo> CommitAsync(SplashView splash, CancellationToken token)
        {
            EndpointInfo endpoint = await DiscoveryProbe.WaitForEndpointAsync(TimeSpan.FromMilliseconds(250), EndpointConfirmationTimeout, token);
            if (endpoint == null || !await HealthProbe.WaitForReadyAsync(endpoint, TimeSpan.FromMilliseconds(250), EndpointConfirmationTimeout, token))
            {
                throw new InvalidOperationException("The SoAI background service reported readiness without a healthy endpoint. " + DiagnosticsLocation);
            }
            writer.WriteLine("COMMIT");
            Task<string> commitRead = reader.ReadLineAsync();
            Task commitCompleted = await Task.WhenAny(commitRead, Task.Delay(MessageTimeout, token));
            if (commitCompleted != commitRead)
            {
                token.ThrowIfCancellationRequested();
                throw new TimeoutException("The SoAI background service did not confirm this window.");
            }
            if (!string.Equals(await commitRead, "COMMITTED", StringComparison.Ordinal))
            {
                throw new InvalidOperationException("The SoAI background service did not confirm this window.");
            }
            ready = true;
            splash.SetStatus(SplashMessage.Step("opening"));
            return endpoint;
        }

        internal async Task<bool> WaitForBackendFailureAsync()
        {
            try
            {
                return string.Equals(await reader.ReadLineAsync().ConfigureAwait(false), "BACKEND_FAILED", StringComparison.Ordinal);
            }
            catch (IOException) { return false; }
            catch (ObjectDisposedException) { return false; }
            catch (OperationCanceledException) { return false; }
        }

        private void TryCancel()
        {
            try
            {
                if (pipe.IsConnected)
                {
                    writer.WriteLine("CANCEL");
                }
            }
            catch (IOException)
            {
            }
            catch (ObjectDisposedException)
            {
            }
        }

        public void Release(bool stopBackend)
        {
            try
            {
                if (!released)
                {
                    released = true;
                    if (ready && pipe.IsConnected)
                    {
                        writer.WriteLine(stopBackend ? "STOP" : "RELEASE");
                    }
                    else
                    {
                        TryCancel();
                    }
                }
            }
            finally
            {
                Dispose();
            }
        }

        public void Dispose()
        {
            if (!released)
            {
                released = true;
                TryCancel();
            }
            try
            {
                writer.Dispose();
            }
            catch (IOException)
            {
            }
            finally
            {
                try
                {
                    reader.Dispose();
                }
                finally
                {
                    pipe.Dispose();
                }
            }
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint serverProcessId);
    }
}
