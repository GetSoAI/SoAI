// SoAI Windows launcher LauncherForm.WebView [LauncherForm.WebView.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed partial class LauncherForm : Form
    {
        private async Task EnsureWebViewAsync()
        {
            try
            {
                string browserExecutableFolder = paths.ResolveWebView2RuntimeDirectory();
                EnsureWebViewRuntimeAvailable(browserExecutableFolder);
                string userDataFolder = Path.Combine(LauncherPaths.UserStateDirectory, "launcher-webview2", LauncherPaths.StableRootIdentity(paths.RootDirectory));
                Directory.CreateDirectory(userDataFolder);
                string resolvedBrowserExecutableFolder = string.IsNullOrWhiteSpace(browserExecutableFolder) ? null : browserExecutableFolder;
                CoreWebView2EnvironmentOptions options = new CoreWebView2EnvironmentOptions(
                    "--force-prefers-no-reduced-motion " +
                    "--disable-renderer-backgrounding " +
                    "--disable-backgrounding-occluded-windows " +
                    "--disable-background-timer-throttling");
                options.IsCustomCrashReportingEnabled = true;
                try
                {
                    webViewEnvironment = await CoreWebView2Environment.CreateAsync(resolvedBrowserExecutableFolder, userDataFolder, options);
                    await webView.EnsureCoreWebView2Async(webViewEnvironment);
                }
                catch (Exception ex)
                {
                    throw new InvalidOperationException("The Microsoft Edge WebView2 Runtime is missing or damaged. Please reinstall SoAI.", ex);
                }
                await ConfigureWebViewAsync(webView, this, true);
                await splash.AttachWebViewAsync(webViewEnvironment);
            }
            catch
            {
                shutdownToken.Cancel();
                throw;
            }
        }

        private async Task ConfigureWebViewAsync(WebView2 targetWebView, Form hostForm, bool mainWindow)
        {
            CoreWebView2 core = targetWebView.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.AreBrowserAcceleratorKeysEnabled = true;
            core.Settings.IsPinchZoomEnabled = false;
            core.ServerCertificateErrorDetected += delegate(object sender, CoreWebView2ServerCertificateErrorDetectedEventArgs e)
            {
                if (LoopbackCertificatePolicy.IsLoopbackUri(e.RequestUri))
                {
                    e.Action = CoreWebView2ServerCertificateErrorAction.AlwaysAllow;
                }
            };
            core.PermissionRequested += delegate(object sender, CoreWebView2PermissionRequestedEventArgs e)
            {
                HandlePermissionRequest(e);
            };
            core.NavigationStarting += delegate(object sender, CoreWebView2NavigationStartingEventArgs e)
            {
                HandleNavigationStarting(e, hostForm);
            };
            core.NewWindowRequested += async delegate(object sender, CoreWebView2NewWindowRequestedEventArgs e)
            {
                await HandleNewWindowRequestedAsync(e, hostForm);
            };
            core.DownloadStarting += delegate(object sender, CoreWebView2DownloadStartingEventArgs e)
            {
                HandleDownloadStarting(e, hostForm);
            };
            core.ContainsFullScreenElementChanged += delegate
            {
                FullScreenMode.Set(hostForm, core.ContainsFullScreenElement);
            };
            if (mainWindow)
            {
                await DesktopLauncherBridge.AttachAsync(core, IsTrustedContentUri, BeginUpdateHandoff, SignalFrontendRevealed, ApplyWebAppearance);
            }
            else
            {
                await core.AddScriptToExecuteOnDocumentCreatedAsync(DesktopLauncherBridge.CapabilityScript);
            }
            await core.AddScriptToExecuteOnDocumentCreatedAsync(
                "(function(){try{document.documentElement.style.webkitFontSmoothing='auto';document.documentElement.setAttribute('data-animation-speed','normal');document.documentElement.removeAttribute('data-transition-level');document.addEventListener('DOMContentLoaded',function(){document.body&&document.body.classList.remove('reduce-motions');},{once:true});}catch(e){}})();");
            core.DocumentTitleChanged += delegate
            {
                string title = core.DocumentTitle;
                if (!string.IsNullOrWhiteSpace(title))
                {
                    hostForm.Text = title;
                }
            };
            core.ProcessFailed += delegate(object sender, CoreWebView2ProcessFailedEventArgs e)
            {
                if (mainWindow)
                {
                    if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                    {
                        splash.DetachWebView();
                    }
                    splash.ShowFailure(SplashMessage.Failure("startup"), SplashMessage.Failure("webViewStopped"), SplashMessage.Literal(e.ProcessFailedKind.ToString()));
                    splash.Visible = true;
                    splash.BringToFront();
                }
                else if (!hostForm.IsDisposed)
                {
                    hostForm.Close();
                }
            };
        }

        private void ApplyWebAppearance(LauncherAppearance next, bool light)
        {
            if (!next.SameAs(appearance))
            {
                appearance = next;
                next.Save(LauncherPaths.UserStateDirectory);
            }
            lightTheme = light;
            LauncherAppearance.ApplyToWindow(this, light);
            webView.DefaultBackgroundColor = LauncherAppearance.BackgroundFor(light);
            splash.SetAppearance(next, light);
            foreach (DetachedWebViewForm window in DesktopSession.DetachedWindows)
            {
                window.ApplyTheme(light);
            }
        }

        private void HandlePermissionRequest(CoreWebView2PermissionRequestedEventArgs e)
        {
            bool trusted = IsTrustedContentUri(e.Uri);
            bool allowed = trusted && IsAllowedSoAIPermission(e.PermissionKind);
            e.State = allowed ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
            e.SavesInProfile = false;
            e.Handled = true;
        }

        private void HandleNavigationStarting(CoreWebView2NavigationStartingEventArgs e, Form hostForm)
        {
            if (IsEmbeddedContentUri(e.Uri))
            {
                DetachedWebViewForm detached = hostForm as DetachedWebViewForm;
                if (detached != null && IsTrustedContentUri(e.Uri))
                {
                    detached.Reveal();
                }
                return;
            }

            e.Cancel = true;
            if (activeEndpoint != null && activeEndpoint.IsTransportChangeUri(e.Uri)) return;
            TrustedWebContent.TryOpenExternalUri(e.Uri, e.IsUserInitiated);
        }

        private static bool IsAllowedSoAIPermission(CoreWebView2PermissionKind kind)
        {
            return kind == CoreWebView2PermissionKind.Microphone
                || kind == CoreWebView2PermissionKind.Camera
                || kind == CoreWebView2PermissionKind.Notifications
                || kind == CoreWebView2PermissionKind.ClipboardRead
                || kind == CoreWebView2PermissionKind.MultipleAutomaticDownloads
                || kind == CoreWebView2PermissionKind.FileReadWrite
                || kind == CoreWebView2PermissionKind.Autoplay
                || kind == CoreWebView2PermissionKind.PersistentStorage;
        }

        private async Task HandleNewWindowRequestedAsync(CoreWebView2NewWindowRequestedEventArgs e, Form owner)
        {
            e.Handled = true;
            string uri = e.Uri ?? string.Empty;
            if (!IsEmbeddedContentUri(uri))
            {
                if (activeEndpoint != null && activeEndpoint.IsTransportChangeUri(uri)) return;
                TrustedWebContent.TryOpenExternalUri(uri, e.IsUserInitiated);
                return;
            }

            CoreWebView2Deferral deferral = e.GetDeferral();
            DetachedWebViewForm window = null;
            try
            {
                window = new DetachedWebViewForm(owner.Icon, lightTheme);
                DesktopSession.RegisterDetachedWindow(window);
                await window.InitializeAsync(webViewEnvironment);
                if (DesktopSession.IsClosing || window.IsDisposed) { return; }
                await ConfigureWebViewAsync(window.WebView, window, false);
                if (DesktopSession.IsClosing || window.IsDisposed) { return; }
                e.NewWindow = window.WebView.CoreWebView2;
                if (TrustedWebContent.IsBlankWindowUri(uri))
                {
                    window.ShowHidden();
                }
                else
                {
                    window.Show();
                }
            }
            catch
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
            finally
            {
                deferral.Complete();
            }
        }

        private bool IsTrustedContentUri(string uri)
        {
            EndpointInfo endpoint = activeEndpoint;
            if (endpoint != null)
            {
                return endpoint.IsSameOrigin(uri);
            }
            return TrustedWebContent.IsTrustedAppUri(uri);
        }

        private bool IsEmbeddedContentUri(string uri)
        {
            return TrustedWebContent.IsBlankWindowUri(uri) || IsTrustedContentUri(uri) || TrustedWebContent.IsWebViewGeneratedContentUri(uri);
        }

        private static void HandleDownloadStarting(CoreWebView2DownloadStartingEventArgs e, Form hostForm)
        {
            try
            {
                DetachedWebViewForm detached = hostForm as DetachedWebViewForm;
                bool hiddenPopupDownload = detached != null && detached.HiddenUntilContent;
                string directory = DownloadTargets.ResolveDownloadDirectory();
                Directory.CreateDirectory(directory);
                string fileName = DownloadTargets.ResolveFileName(e);
                e.ResultFilePath = DownloadTargets.ResolveUniquePath(directory, fileName);
                e.Cancel = false;
                e.Handled = hiddenPopupDownload;
                if (hiddenPopupDownload && e.DownloadOperation != null)
                {
                    CloseHiddenPopupAfterDownload(e.DownloadOperation, detached);
                }
            }
            catch
            {
                e.Handled = false;
            }
        }

        private static void CloseHiddenPopupAfterDownload(CoreWebView2DownloadOperation operation, DetachedWebViewForm window)
        {
            EventHandler<object> stateChanged = null;
            stateChanged = delegate
            {
                if (string.Equals(operation.State.ToString(), "InProgress", StringComparison.OrdinalIgnoreCase))
                {
                    return;
                }
                operation.StateChanged -= stateChanged;
                if (window == null || window.IsDisposed)
                {
                    return;
                }
                try
                {
                    window.BeginInvoke(new MethodInvoker(delegate
                    {
                        if (!window.IsDisposed && window.HiddenUntilContent)
                        {
                            window.Close();
                        }
                    }));
                }
                catch
                {
                }
            };
            operation.StateChanged += stateChanged;
            stateChanged(operation, null);
        }

        private static void EnsureWebViewRuntimeAvailable(string browserExecutableFolder)
        {
            try
            {
                string resolvedBrowserExecutableFolder = string.IsNullOrWhiteSpace(browserExecutableFolder) ? null : browserExecutableFolder;
                string version = CoreWebView2Environment.GetAvailableBrowserVersionString(resolvedBrowserExecutableFolder);
                if (string.IsNullOrWhiteSpace(version))
                {
                    throw new InvalidOperationException("WebView2 version was not reported.");
                }
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException("The Microsoft Edge WebView2 Runtime is missing or damaged. Please reinstall SoAI.", ex);
            }
        }
    }
}
