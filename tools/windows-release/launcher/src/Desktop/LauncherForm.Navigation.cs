// SoAI Windows launcher LauncherForm.Navigation [LauncherForm.Navigation.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using System;
using System.Diagnostics;
using System.Linq;
using System.Runtime.ExceptionServices;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed partial class LauncherForm : Form
    {
        private async Task<EndpointInfo> ResolveProfileEndpointAsync(EndpointInfo endpoint, CancellationToken token)
        {
            string cookieName = endpoint.AuthenticationCookieName;
            var cookies = await webView.CoreWebView2.CookieManager.GetCookiesAsync(endpoint.BaseUrl);
            token.ThrowIfCancellationRequested();
            if (cookies.Any(cookie => cookie.Name == cookieName && !string.IsNullOrEmpty(cookie.Value)))
            {
                return endpoint;
            }
            EndpointInfo alternate = new EndpointInfo(endpoint.Scheme,
                endpoint.Host == "127.0.0.1" ? "localhost" : "127.0.0.1", endpoint.Port);
            var alternateCookies = await webView.CoreWebView2.CookieManager.GetCookiesAsync(alternate.BaseUrl);
            token.ThrowIfCancellationRequested();
            if (alternateCookies.Any(cookie => cookie.Name == cookieName && !string.IsNullOrEmpty(cookie.Value))
                && await HealthProbe.IsReadyAsync(alternate, token))
            {
                return alternate;
            }
            return endpoint;
        }

        private async Task NavigateAndRevealAsync(EndpointInfo endpoint, CancellationToken token)
        {
            await navigationGate.WaitAsync(token);
            try
            {
                token.ThrowIfCancellationRequested();
                endpoint = await ResolveProfileEndpointAsync(endpoint, token);
                string destination = pendingEndpointRoute == null
                    ? endpoint.RebaseAppUri(webView.CoreWebView2.Source, activeEndpoint) ?? endpoint.BaseUrl
                    : endpoint.BaseUrl.TrimEnd('/') + pendingEndpointRoute;
                activeEndpoint = endpoint;
                CoreWebView2 core = webView.CoreWebView2;
                for (int attempt = 0; attempt < 2; attempt++)
                {
                    token.ThrowIfCancellationRequested();
                    string navigationAttempt = Guid.NewGuid().ToString("N");
                    activeNavigationAttempt = navigationAttempt;
                    splash.SetStatus(SplashMessage.Step(attempt == 0 ? "opening" : "reconnecting"));
                    frontendRevealed = new TaskCompletionSource<bool>();
                    string attemptScript = null;
                    string bootHandoffScript = null;
                    ulong? navigationId = null;
                    bool certificateDecisionPending = false;
                    TaskCompletionSource<bool> navigation = new TaskCompletionSource<bool>();
                    ExceptionDispatchInfo navigationTimeout = null;
                    EventHandler<CoreWebView2NavigationStartingEventArgs> starting = delegate(object sender, CoreWebView2NavigationStartingEventArgs eventArguments)
                    {
                        if (activeNavigationAttempt == navigationAttempt && endpoint.IsSameOrigin(eventArguments.Uri))
                        {
                            if (navigationId.HasValue && navigationId.Value != eventArguments.NavigationId && !certificateDecisionPending)
                            {
                                navigation.TrySetException(new InvalidOperationException("The app window navigation was superseded."));
                            }
                            else
                            {
                                navigationId = eventArguments.NavigationId;
                                certificateDecisionPending = false;
                            }
                        }
                    };
                    EventHandler<CoreWebView2NavigationCompletedEventArgs> completed = delegate(object sender, CoreWebView2NavigationCompletedEventArgs eventArguments)
                    {
                        if (activeNavigationAttempt != navigationAttempt || !navigationId.HasValue || navigationId.Value != eventArguments.NavigationId)
                        {
                            return;
                        }
                        if (eventArguments.IsSuccess && endpoint.IsSameOrigin(core.Source))
                        {
                            navigation.TrySetResult(true);
                        }
                        else if (!eventArguments.IsSuccess && endpoint.Scheme == "https"
                            && IsCertificateNavigationFailure(eventArguments.WebErrorStatus))
                        {
                            certificateDecisionPending = true;
                        }
                        else
                        {
                            navigation.TrySetException(new InvalidOperationException("The SoAI WebUI failed to load: " + eventArguments.WebErrorStatus.ToString()));
                        }
                    };
                    try
                    {
                        bool reloadDocument = IsCurrentAppDocument(core.Source, destination);
                        string routeScript = BuildReloadRouteScript(destination, reloadDocument);
                        attemptScript = await core.AddScriptToExecuteOnDocumentCreatedAsync(
                            "Object.defineProperty(window,'soaiLauncherNavigationAttempt',{value:'" + navigationAttempt + "',writable:false,configurable:false});" + routeScript);
                        token.ThrowIfCancellationRequested();
                        bootHandoffScript = splash.UsesWebView
                            ? await core.AddScriptToExecuteOnDocumentCreatedAsync(splash.BuildBootHandoffScript())
                            : null;
                        token.ThrowIfCancellationRequested();
                        core.NavigationStarting += starting;
                        core.NavigationCompleted += completed;
                        if (reloadDocument) core.Reload();
                        else core.Navigate(destination);
                        await WaitForNavigationAsync(endpoint, navigation, token);
                        await WaitForFrontendReadyAsync(endpoint, navigationAttempt, frontendRevealed.Task, token);
                        break;
                    }
                    catch (TimeoutException exception)
                    {
                        navigationTimeout = ExceptionDispatchInfo.Capture(exception);
                    }
                    finally
                    {
                        activeNavigationAttempt = null;
                        core.NavigationStarting -= starting;
                        core.NavigationCompleted -= completed;
                        if (!webView.IsDisposed)
                        {
                            if (bootHandoffScript != null) core.RemoveScriptToExecuteOnDocumentCreated(bootHandoffScript);
                            if (attemptScript != null) core.RemoveScriptToExecuteOnDocumentCreated(attemptScript);
                        }
                    }
                    if (navigationTimeout != null)
                    {
                        if (attempt != 0 || !await HealthProbe.IsReadyAsync(endpoint, token))
                        {
                            navigationTimeout.Throw();
                        }
                        LauncherDiagnostics.WriteStartupFailure(paths, navigationTimeout.SourceException);
                    }
                }
                token.ThrowIfCancellationRequested();
                splash.BringToFront();
                await splash.ExitAsync(token);
                token.ThrowIfCancellationRequested();
                splash.Visible = false;
                ActiveControl = webView;
                webView.Select();
                webView.Focus();
                pendingEndpointRoute = null;
            }
            finally
            {
                navigationGate.Release();
            }
        }

        private async Task WaitForNavigationAsync(EndpointInfo endpoint, TaskCompletionSource<bool> navigation, CancellationToken token)
        {
            Stopwatch duration = Stopwatch.StartNew();
            TimeSpan? unhealthySince = null;
            using (token.Register(delegate { navigation.TrySetCanceled(); }))
            {
                while (duration.Elapsed < TimeSpan.FromSeconds(45))
                {
                    token.ThrowIfCancellationRequested();
                    Task completed = await Task.WhenAny(navigation.Task, Task.Delay(250, token));
                    if (completed == navigation.Task)
                    {
                        await navigation.Task;
                        return;
                    }
                    if (await HealthProbe.IsReadyAsync(endpoint, token))
                    {
                        unhealthySince = null;
                    }
                    else if (!unhealthySince.HasValue)
                    {
                        unhealthySince = duration.Elapsed;
                    }
                    else if (duration.Elapsed - unhealthySince.Value > TimeSpan.FromSeconds(5))
                    {
                        throw new InvalidOperationException("SoAI became unavailable while the app window was opening.");
                    }
                }
            }
            throw new TimeoutException("The SoAI WebUI did not finish opening within 45 seconds.");
        }

        private static bool IsCertificateNavigationFailure(CoreWebView2WebErrorStatus status)
        {
            return status == CoreWebView2WebErrorStatus.CertificateCommonNameIsIncorrect
                || status == CoreWebView2WebErrorStatus.CertificateExpired
                || status == CoreWebView2WebErrorStatus.ClientCertificateContainsErrors
                || status == CoreWebView2WebErrorStatus.CertificateRevoked
                || status == CoreWebView2WebErrorStatus.CertificateIsInvalid;
        }

        private static bool IsCurrentAppDocument(string source, string destination)
        {
            Uri current;
            Uri target;
            return Uri.TryCreate(source, UriKind.Absolute, out current)
                && Uri.TryCreate(destination, UriKind.Absolute, out target)
                && string.Equals(current.GetLeftPart(UriPartial.Authority), target.GetLeftPart(UriPartial.Authority), StringComparison.OrdinalIgnoreCase)
                && string.Equals(current.PathAndQuery, target.PathAndQuery, StringComparison.Ordinal);
        }

        private static string BuildReloadRouteScript(string destination, bool reloadDocument)
        {
            if (!reloadDocument) return string.Empty;
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            string origin = new Uri(destination).GetLeftPart(UriPartial.Authority);
            return "if(window===window.top&&location.origin===" + serializer.Serialize(origin) + ")history.replaceState(history.state,''," + serializer.Serialize(destination) + ");";
        }

        private async Task WaitForFrontendReadyAsync(EndpointInfo endpoint, string navigationAttempt, Task<bool> revealed, CancellationToken token)
        {
            Stopwatch duration = Stopwatch.StartNew();
            bool revealObserved = false;
            while (duration.Elapsed < TimeSpan.FromSeconds(60))
            {
                token.ThrowIfCancellationRequested();
                if (activeNavigationAttempt != navigationAttempt || webView.IsDisposed)
                {
                    throw new OperationCanceledException(token);
                }
                if (!revealObserved && revealed.IsCompleted)
                {
                    if (!await revealed)
                    {
                        throw new InvalidOperationException("The SoAI WebUI did not confirm that it became interactive.");
                    }
                    revealObserved = true;
                }
                if (readinessEvaluation == null)
                {
                    readinessEvaluationAttempt = navigationAttempt;
                    readinessEvaluation = webView.CoreWebView2.ExecuteScriptAsync(
                        "(function(){if(window.soaiLauncherNavigationAttempt!=='" + navigationAttempt + "')return false;var documentRoot=document.documentElement;var preloader=document.getElementById('page-preloader');var login=document.querySelector('form,input[name=\"username\"],#username,[autocomplete=\"username\"]');return !!(document.readyState==='complete' && ((!documentRoot || !documentRoot.hasAttribute('data-soai-boot-state')) || login) && (!preloader || !preloader.isConnected || preloader.classList.contains('page-preloader--exiting') || login));})()");
                    readinessEvaluation.ContinueWith(delegate(Task<string> evaluation)
                    {
                        AggregateException failure = evaluation.Exception;
                        if (failure != null && activeNavigationAttempt != navigationAttempt && !closeRequested)
                        {
                            LauncherDiagnostics.WriteStartupFailure(paths, failure);
                        }
                    }, CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
                }
                Task<string> scriptTask = readinessEvaluation;
                TimeSpan remaining = TimeSpan.FromSeconds(60) - duration.Elapsed;
                if (remaining <= TimeSpan.Zero) break;
                Task completed = await Task.WhenAny(scriptTask, Task.Delay(remaining < TimeSpan.FromSeconds(1) ? remaining : TimeSpan.FromSeconds(1), token));
                if (completed != scriptTask) continue;
                string evaluationAttempt = readinessEvaluationAttempt;
                readinessEvaluation = null;
                readinessEvaluationAttempt = null;
                if (evaluationAttempt != navigationAttempt)
                {
                    continue;
                }
                string result = await scriptTask;
                token.ThrowIfCancellationRequested();
                if (activeNavigationAttempt == navigationAttempt && endpoint.IsSameOrigin(webView.CoreWebView2.Source)
                    && string.Equals(result, "true", StringComparison.OrdinalIgnoreCase))
                {
                    return;
                }
                remaining = TimeSpan.FromSeconds(60) - duration.Elapsed;
                if (remaining > TimeSpan.Zero) await Task.Delay(remaining < TimeSpan.FromMilliseconds(250) ? remaining : TimeSpan.FromMilliseconds(250), token);
            }
            throw new TimeoutException("The SoAI WebUI loaded, but the app did not become interactive within 60 seconds.");
        }

        private void SignalFrontendRevealed()
        {
            TaskCompletionSource<bool> signal = frontendRevealed;
            if (signal != null)
            {
                signal.TrySetResult(true);
            }
        }

        private async Task MonitorEndpointAsync(CancellationToken token)
        {
            int delayMilliseconds = 2000;
            int healthyObservations = 0;
            Random jitter = new Random();
            try
            {
                while (true)
                {
                    await Task.Delay(delayMilliseconds + jitter.Next(0, 250), token);
                    if (updateHandoffVersion != null) continue;
                    bool ready = await ReconnectEndpointAsync(token);
                    healthyObservations = ready ? Math.Min(healthyObservations + 1, 3) : 0;
                    if (!ready) delayMilliseconds = Math.Min(delayMilliseconds * 2, 10000);
                    else if (healthyObservations == 3) delayMilliseconds = 2000;
                }
            }
            catch (Exception exception)
            {
                if (exception is OperationCanceledException && token.IsCancellationRequested) return;
                string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, exception);
                ShowUpdateSplash(SplashMessage.Step("reconnecting"));
                splash.ShowFailure(SplashMessage.Failure("startup"), DescribeStartupFailure(exception, diagnosticPath));
            }
        }

        private async Task<bool> ReconnectEndpointAsync(CancellationToken token)
        {
            EndpointInfo previous = activeEndpoint;
            if (previous == null) return true;
            if (await HealthProbe.IsReadyAsync(previous, token))
            {
                if (pendingEndpointRoute != null && !await ReconnectMainWindowAsync(previous, token)) return false;
                return await ReconnectDetachedWindowsAsync(token);
            }
            EndpointInfo discovered = await DiscoveryProbe.TryResolveAsync(token);
            if (discovered == null || previous.IsSameOrigin(discovered.BaseUrl)
                || !await HealthProbe.IsReadyAsync(discovered, token)) return false;
            token.ThrowIfCancellationRequested();
            if (updateHandoffVersion != null || !ReferenceEquals(previous, activeEndpoint)) return false;
            foreach (DetachedWebViewForm window in DesktopSession.DetachedWindows)
            {
                if (window.IsDisposed || window.WebView.IsDisposed || window.WebView.CoreWebView2 == null
                    || detachedEndpointNavigations.Any(pending => ReferenceEquals(pending.Window, window))) continue;
                CoreWebView2 detached = window.WebView.CoreWebView2;
                try
                {
                    if (!previous.IsSameOrigin(detached.Source)) continue;
                    string context = await detached.ExecuteScriptAsync("(function(){var request=new CustomEvent('soai:desktop-detached-context-capture',{detail:{context:null}});window.dispatchEvent(request);return request.detail.context;})()");
                    token.ThrowIfCancellationRequested();
                    if (window.IsDisposed || window.WebView.IsDisposed || !ReferenceEquals(detached, window.WebView.CoreWebView2)) continue;
                    detachedEndpointNavigations.Add(new DetachedEndpointNavigation { Window = window, Source = detached.Source, Endpoint = previous, Context = context });
                }
                catch (Exception)
                {
                    token.ThrowIfCancellationRequested();
                    if (!window.IsDisposed && !window.WebView.IsDisposed) throw;
                }
            }
            if (pendingEndpointRoute == null)
            {
                string destination = discovered.RebaseAppUri(webView.CoreWebView2.Source, previous) ?? discovered.BaseUrl;
                string origin = discovered.BaseUrl.TrimEnd('/');
                pendingEndpointRoute = destination.Substring(origin.Length);
            }
            if (!await ReconnectMainWindowAsync(discovered, token)) return false;
            return await ReconnectDetachedWindowsAsync(token);
        }

        private async Task<bool> ReconnectMainWindowAsync(EndpointInfo endpoint, CancellationToken token)
        {
            ShowUpdateSplash(SplashMessage.Step("reconnecting"));
            try
            {
                await NavigateAndRevealAsync(endpoint, token);
                endpointNavigationFailureReported = false;
                return true;
            }
            catch (Exception exception)
            {
                token.ThrowIfCancellationRequested();
                if (!IsRecoverableNavigationFailure(exception)) throw;
                if (!endpointNavigationFailureReported)
                {
                    endpointNavigationFailureReported = true;
                    string diagnosticPath = LauncherDiagnostics.WriteStartupFailure(paths, exception);
                    splash.ShowFailure(SplashMessage.Failure("startup"), DescribeStartupFailure(exception, diagnosticPath));
                }
                return false;
            }
        }

        private async Task<bool> ReconnectDetachedWindowsAsync(CancellationToken token)
        {
            if (detachedEndpointNavigations.Count == 0) return true;
            var cookies = await webView.CoreWebView2.CookieManager.GetCookiesAsync(activeEndpoint.BaseUrl);
            token.ThrowIfCancellationRequested();
            if (!cookies.Any(cookie => cookie.Name == activeEndpoint.AuthenticationCookieName && !string.IsNullOrEmpty(cookie.Value))) return false;
            string authenticated = await webView.CoreWebView2.ExecuteScriptAsync(
                "(function(){var header=document.querySelector('.header');return !!(document.querySelector('.page-content-ready')&&header&&!header.classList.contains('u-hidden')&&!document.querySelector('#username'));})()");
            token.ThrowIfCancellationRequested();
            if (authenticated != "true") return false;
            bool allReady = true;
            foreach (DetachedEndpointNavigation pending in detachedEndpointNavigations.ToArray())
            {
                DetachedWebViewForm window = pending.Window;
                if (window.IsDisposed || window.WebView.IsDisposed || window.WebView.CoreWebView2 == null)
                {
                    detachedEndpointNavigations.Remove(pending);
                    continue;
                }
                CoreWebView2 detached = window.WebView.CoreWebView2;
                string destination = activeEndpoint.RebaseAppUri(pending.Source, pending.Endpoint);
                if (destination == null) throw new InvalidOperationException("A detached window no longer belongs to the reconnecting SoAI endpoint.");
                string script = null;
                TaskCompletionSource<bool> navigation = new TaskCompletionSource<bool>();
                EventHandler<CoreWebView2NavigationCompletedEventArgs> completed = delegate(object sender, CoreWebView2NavigationCompletedEventArgs arguments)
                {
                    if (arguments.IsSuccess && activeEndpoint.IsSameOrigin(detached.Source)) navigation.TrySetResult(true);
                    else if (!arguments.IsSuccess && !IsCertificateNavigationFailure(arguments.WebErrorStatus)) navigation.TrySetException(new InvalidOperationException("The detached SoAI window failed to load: " + arguments.WebErrorStatus.ToString()));
                };
                FormClosedEventHandler closed = delegate { navigation.TrySetCanceled(); };
                try
                {
                    bool reloadDocument = IsCurrentAppDocument(detached.Source, destination);
                    string origin = new Uri(destination).GetLeftPart(UriPartial.Authority);
                    JavaScriptSerializer serializer = new JavaScriptSerializer();
                    string contextScript = pending.Context != null && pending.Context != "null"
                        ? "if(window===window.top&&location.origin===" + serializer.Serialize(origin) + ")Object.defineProperty(window,'soaiDesktopLauncherDetachedContext',{value:JSON.parse(" + serializer.Serialize(pending.Context) + "),configurable:true});"
                        : string.Empty;
                    script = await detached.AddScriptToExecuteOnDocumentCreatedAsync(BuildReloadRouteScript(destination, reloadDocument) + contextScript);
                    token.ThrowIfCancellationRequested();
                    detached.NavigationCompleted += completed;
                    window.FormClosed += closed;
                    if (reloadDocument) detached.Reload();
                    else detached.Navigate(destination);
                    await WaitForNavigationAsync(activeEndpoint, navigation, token);
                    detachedEndpointNavigations.Remove(pending);
                }
                catch (Exception exception)
                {
                    token.ThrowIfCancellationRequested();
                    if (window.IsDisposed)
                    {
                        detachedEndpointNavigations.Remove(pending);
                        continue;
                    }
                    if (!IsRecoverableNavigationFailure(exception)) throw;
                    if (!pending.FailureReported)
                    {
                        pending.FailureReported = true;
                        LauncherDiagnostics.WriteStartupFailure(paths, exception);
                    }
                    window.Text = "Reconnecting to SoAI...";
                    allReady = false;
                }
                finally
                {
                    detached.NavigationCompleted -= completed;
                    window.FormClosed -= closed;
                    if (script != null && !window.WebView.IsDisposed) detached.RemoveScriptToExecuteOnDocumentCreated(script);
                }
            }
            return allReady;
        }

        private static bool IsRecoverableNavigationFailure(Exception exception)
        {
            return exception is InvalidOperationException || exception is TimeoutException || exception is COMException;
        }

        private sealed class DetachedEndpointNavigation
        {
            public DetachedWebViewForm Window;
            public EndpointInfo Endpoint;
            public string Source;
            public string Context;
            public bool FailureReported;
        }
    }
}
