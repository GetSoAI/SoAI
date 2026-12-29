// SoAI Windows launcher LauncherForm.Lifetime [LauncherForm.Lifetime.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed partial class LauncherForm : Form
    {
        private async void BeginUpdateHandoff(string targetVersion)
        {
            if (updateHandoffVersion != null || closeRequested)
            {
                return;
            }
            updateHandoffVersion = targetVersion;
            updateHandoffTask = MonitorUpdateHandoffAsync(activeEndpoint, targetVersion, shutdownToken.Token);
            await updateHandoffTask;
        }

        private async Task MonitorUpdateHandoffAsync(EndpointInfo endpoint, string targetVersion, CancellationToken token)
        {
            try
            {
                DateTime shutdownDeadline = DateTime.UtcNow.Add(UpdateShutdownTimeout);
                while (endpoint != null && await HealthProbe.IsReadyAsync(endpoint, token))
                {
                    if (DateTime.UtcNow >= shutdownDeadline)
                    {
                        updateHandoffVersion = null;
                        return;
                    }
                    await Task.Delay(UpdateProbeInterval, token);
                }
                if (UpdateProgressWindow.TryStart(paths, targetVersion))
                {
                    CloseQuietly();
                    return;
                }
                ShowUpdateSplash(SplashMessage.Step("installingUpdate", "version", targetVersion), SplashMessage.Notice("reopen"), SplashMessage.Notice("duration"));
                DateTime installDeadline = DateTime.UtcNow.Add(UpdateInstallTimeout);
                while (DateTime.UtcNow < installDeadline)
                {
                    await Task.Delay(UpdateProbeInterval, token);
                    EndpointInfo resumed = await DiscoveryProbe.TryResolveAsync(token);
                    if (resumed != null && await HealthProbe.IsReadyAsync(resumed, token))
                    {
                        updateHandoffVersion = null;
                        splash.SetStatus(SplashMessage.Step("reconnecting"));
                        await NavigateAndRevealAsync(resumed, token);
                        return;
                    }
                }
                splash.ShowFailure(SplashMessage.Failure("updateTimeout"), SplashMessage.Failure("restartAfterUpdate"));
            }
            catch (OperationCanceledException)
            {
            }
            catch (Exception exception)
            {
                string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, exception);
                ShowUpdateSplash(FinishingUpdateStatus);
                splash.ShowFailure(SplashMessage.Failure("reopen"), DescribeStartupFailure(exception, diagnosticPath));
            }
        }

        private void ShowUpdateSplash(SplashMessage status, params SplashMessage[] notices)
        {
            if (!Controls.Contains(splash))
            {
                Controls.Add(splash);
            }
            splash.Restart(status, notices);
            splash.Visible = true;
            splash.BringToFront();
        }

        private async Task ObserveBackendFailureAsync(BackendServiceSession session)
        {
            if (await session.WaitForBackendFailureAsync() && ReferenceEquals(backendSession, session)
                && !closeRequested && updateHandoffVersion == null)
            {
                ReleaseBackend(true);
                CloseQuietly();
            }
        }

        private async void OnFormClosing(object sender, FormClosingEventArgs e)
        {
            if (closeCompleted)
            {
                return;
            }
            e.Cancel = true;
            if (closeRequested)
            {
                return;
            }

            if (DesktopSession.TryDismissMainWindow(e.CloseReason)) { return; }
            DesktopSession.BeginShutdown();

            closeRequested = true;
            shutdownToken.Cancel();
            await Task.Yield();
            if (startupTask != null) await startupTask;
            if (updateHandoffTask != null) await updateHandoffTask;
            if (endpointMonitorTask != null) await endpointMonitorTask;
            await navigationGate.WaitAsync();
            try
            {
                ReleaseBackend();
                if (backendFailureTask != null) await backendFailureTask;
                CloseDetachedWindows();
                closeCompleted = true;
                Close();
            }
            finally
            {
                navigationGate.Release();
            }
        }

        internal void CloseQuietly()
        {
            if (closeRequested)
            {
                return;
            }
            DesktopSession.BeginShutdown();
            Close();
        }

        internal void ReleaseBackend(bool backendStopped = false)
        {
            BackendServiceSession session = backendSession;
            backendSession = null;
            if (session == null)
            {
                return;
            }
            try
            {
                if (backendStopped) { session.Dispose(); }
                else { session.Release(updateHandoffVersion == null); }
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
            }
        }

        private void CloseDetachedWindows()
        {
            foreach (Form window in DesktopSession.ReleaseDetachedWindows())
            {
                try
                {
                    if (window != null && !window.IsDisposed)
                    {
                        window.Close();
                        if (!window.IsDisposed && !window.Visible)
                        {
                            window.Dispose();
                        }
                    }
                }
                catch
                {
                }
            }
        }
    }
}
