// SoAI Windows launcher LauncherForm [LauncherForm.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed partial class LauncherForm : Form
    {
        private static readonly TimeSpan BackendStartupTimeout = TimeSpan.FromMinutes(20);
        private static readonly TimeSpan UpdateShutdownTimeout = TimeSpan.FromMinutes(15);
        private static readonly TimeSpan UpdateInstallTimeout = TimeSpan.FromMinutes(120);
        private static readonly TimeSpan UpdateProbeInterval = TimeSpan.FromSeconds(1);
        private static readonly SplashMessage FinishingUpdateStatus = SplashMessage.Step("finishingUpdate");

        private readonly LauncherPaths paths;
        private readonly bool afterUpdate;
        private readonly SplashView splash;
        private readonly WebView2 webView;
        private readonly CancellationTokenSource shutdownToken;
        private CoreWebView2Environment webViewEnvironment;
        private EndpointInfo activeEndpoint;
        private BackendServiceSession backendSession;
        private LauncherAppearance appearance;
        private bool lightTheme;
        private TaskCompletionSource<bool> frontendRevealed;
        private readonly SemaphoreSlim navigationGate = new SemaphoreSlim(1, 1);
        private volatile string activeNavigationAttempt;
        private Task<string> readinessEvaluation;
        private string readinessEvaluationAttempt;
        private volatile bool closeRequested;
        private bool closeCompleted;
        private Task startupTask;
        private Task updateHandoffTask;
        private Task endpointMonitorTask;
        private Task backendFailureTask;
        private readonly List<DetachedEndpointNavigation> detachedEndpointNavigations = new List<DetachedEndpointNavigation>();
        private string pendingEndpointRoute;
        private bool endpointNavigationFailureReported;
        private bool startupWindowRevealed;
        private string updateHandoffVersion;

        public int ExitCode { get; private set; }
        internal DesktopWindowSession DesktopSession { get; set; }

        internal bool CanActivateDesktop
        {
            get { return !closeRequested && !DesktopSession.IsClosing && Opacity > 0D && ShowInTaskbar; }
        }

        public LauncherForm(LauncherPaths paths, bool afterUpdate)
        {
            this.paths = paths;
            this.afterUpdate = afterUpdate;
            this.shutdownToken = new CancellationTokenSource();
            this.ExitCode = 0;
            this.appearance = LauncherAppearance.Load(LauncherPaths.UserStateDirectory);
            this.lightTheme = appearance.IsLight;

            this.Text = "SoAI";
            this.StartPosition = FormStartPosition.CenterScreen;
            this.AutoScaleMode = AutoScaleMode.Dpi;
            this.MinimumSize = new Size(980, 680);
            this.Size = new Size(1320, 860);
            this.BackColor = LauncherAppearance.BackgroundFor(lightTheme);
            this.Icon = paths.TryLoadIcon();
            this.Opacity = 0D;
            this.ShowInTaskbar = false;
            this.HandleCreated += delegate { LauncherAppearance.ApplyToWindow(this, lightTheme); };

            this.webView = new WebView2();
            this.webView.Dock = DockStyle.Fill;
            this.webView.Visible = true;
            this.webView.DefaultBackgroundColor = LauncherAppearance.BackgroundFor(lightTheme);
            this.Controls.Add(this.webView);

            this.splash = new SplashView(paths, appearance);
            this.splash.Dock = DockStyle.Fill;
            this.Controls.Add(this.splash);
            this.splash.BringToFront();

            this.FormClosing += OnFormClosing;
            this.Shown += async delegate { startupTask = StartAsync(); await startupTask; };
        }

        private async Task StartAsync()
        {
            if (closeRequested)
            {
                return;
            }
            try
            {
                LauncherDiagnostics.ClearStartupFailure();
                splash.SetStatus(afterUpdate ? FinishingUpdateStatus : SplashMessage.Step("preparing"));
                Task webViewStartup = EnsureWebViewAsync();
                Task<EndpointInfo> backendStartup = EnsureBackendAsync(shutdownToken.Token, webViewStartup);
                await Task.WhenAll(webViewStartup, backendStartup);
                if (afterUpdate)
                {
                    await webView.CoreWebView2.Profile.ClearBrowsingDataAsync(CoreWebView2BrowsingDataKinds.DiskCache);
                }

                splash.SetStatus(afterUpdate ? FinishingUpdateStatus : SplashMessage.Step("starting"));
                EndpointInfo endpoint = await backendStartup;
                activeEndpoint = endpoint;

                splash.SetStatus(afterUpdate ? FinishingUpdateStatus : SplashMessage.Step("preparing"));
                await NavigateAndRevealAsync(endpoint, shutdownToken.Token);
                endpointMonitorTask = MonitorEndpointAsync(shutdownToken.Token);
            }
            catch (OperationCanceledException)
            {
                ExitCode = 0;
                if (!closeRequested)
                {
                    CloseQuietly();
                }
            }
            catch (UpdateRestorationRequiredException restoration)
            {
                try
                {
                    UpdateRecovery.RequestRestoration(paths, restoration.TransactionPath, afterUpdate ? new string[] { LauncherCommand.AfterUpdateArgument } : new string[0]);
                    ExitCode = 0;
                    CloseQuietly();
                }
                catch (Exception ex)
                {
                    ShowStartupFailure(ex);
                }
            }
            catch (Exception ex)
            {
                ShowStartupFailure(ex);
            }
        }

        private void ShowStartupFailure(Exception ex)
        {
            ExitCode = 1;
            string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, ex);
            RevealStartupWindow();
            splash.ShowFailure(SplashMessage.Failure("startup"), DescribeStartupFailure(ex, diagnosticPath));
        }

        private void RevealStartupWindow()
        {
            if (startupWindowRevealed)
            {
                return;
            }
            startupWindowRevealed = true;
            splash.Reveal();
            ShowInTaskbar = true;
            Opacity = 1D;
            Activate();
        }

        private static SplashMessage[] DescribeStartupFailure(Exception ex, string diagnosticPath)
        {
            SplashMessage reason = SplashMessage.Literal(ex == null ? "Unknown startup failure." : ex.Message);
            if (string.IsNullOrWhiteSpace(diagnosticPath))
            {
                return new SplashMessage[] { reason };
            }
            return new SplashMessage[] { reason, SplashMessage.Failure("detailsLocation", "path", diagnosticPath) };
        }

        private async Task<EndpointInfo> EnsureBackendAsync(CancellationToken token, Task webViewStartup)
        {
            EndpointInfo existingEndpoint = await DiscoveryProbe.TryResolveAsync(token);
            bool existingReady = existingEndpoint != null && await HealthProbe.IsReadyAsync(existingEndpoint, token);
            BackendServiceSession session = await BackendServiceSession.OpenAsync(paths, token);
            try
            {
                backendSession = session;
                await webViewStartup;
                if (existingReady)
                {
                    activeEndpoint = existingEndpoint;
                    RevealStartupWindow();
                    splash.SetStatus(afterUpdate ? FinishingUpdateStatus : SplashMessage.Step("opening"));
                }
                RevealStartupWindow();
                NativeImageAllowance readiness = await Task.Run(delegate { return paths.ManagedRuntimeReadinessAllowance(BackendStartupTimeout); });
                EndpointInfo endpoint = await session.WaitForReadyAsync(splash, readiness, token);
                backendFailureTask = ObserveBackendFailureAsync(session);
                return endpoint;
            }
            catch
            {
                if (ReferenceEquals(backendSession, session))
                {
                    backendSession = null;
                    session.Dispose();
                }
                throw;
            }
        }
    }
}
