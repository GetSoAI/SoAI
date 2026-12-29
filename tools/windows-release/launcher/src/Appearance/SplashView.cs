// SoAI Windows launcher SplashView [SplashView.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class SplashView : Control
    {
        private static readonly JavaScriptSerializer Serializer = new JavaScriptSerializer();
        private static readonly DateTime UnixEpoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        private static readonly FontFamily CaptionFamily = ResolveFontFamily();
        private static readonly SplashMessage[] NoDetail = new SplashMessage[0];
        private const int ExitDurationMilliseconds = 300;
        private const float ExitRisePixels = 18.0f;
        private const long RevealDelayMilliseconds = 3000;
        private const long StatusAfterLogoMilliseconds = 3000;
        private const long StepDwellMilliseconds = 1400;
        private const float SpinnerPeriodMilliseconds = 1000.0f;
        private const float SpinnerFadeMilliseconds = 1000.0f;
        private const float MarkMilliseconds = 1000.0f;
        private const float MarkFadeMilliseconds = 600.0f;
        private const float RingMilliseconds = 750.0f;
        private const float StatusMilliseconds = 900.0f;
        private const float StepMilliseconds = 600.0f;
        private const float FailureFadeMilliseconds = 500.0f;
        private const float LogoUnits = 208.0f;
        private const float LogoWidth = 900.0f;
        private const float LogoHeight = 382.0f;
        private const float RingCenterX = 399.588f;
        private const float RingCenterY = 238.622f;
        private const float StartEdge = 288.0f;
        private const float CounterRadius = 80.0f;
        private const float RingMiddle = 94.45f;
        private const float RingWidth = 19.1f;
        private const float GlyphClearance = 111.0f;
        private const float LogoTop = 203.622f;
        private const float LogoBottom = 104.378f;
        private const float LockupOffsetX = -40.412f;
        private const float StatusGap = 60.0f;
        private const float MarkTravel = 64.0f;
        private const float CaptionPixels = 11.52f;
        private const float CaptionLeading = 1.4f;
        private const float CaptionTracking = 0.18f;
        private const float DetailPixels = 12.8f;
        private readonly System.Windows.Forms.Timer timer;
        private readonly SplashRotation rotation;
        private readonly Image darkLogo;
        private readonly Image lightLogo;
        private readonly Image darkBackground;
        private readonly Image lightBackground;
        private readonly string frontendDirectory;
        private readonly string languageDirectory;
        private readonly CometSpinnerRaster spinnerRaster;
        private readonly CometSpinnerRaster mergedRaster;
        private WebView2 webView;
        private bool webReady;
        private bool light;
        private int interfaceScale;
        private string language;
        private SplashCatalog catalog;
        private string catalogRequest;
        private SplashMessage status;
        private SplashMessage[] detail;
        private bool failed;
        private long failedAt;
        private long startedAt;
        private string caption;
        private string previousCaption;
        private long captionChangedAt;
        private long detailChangedAt;
        private bool exiting;
        private float exitProgress;
        private Stopwatch exitStopwatch;
        private TaskCompletionSource<bool> exitCompletion;
        private Rectangle spinnerBounds;
        private Bitmap markLayer;

        public SplashView(LauncherPaths paths, LauncherAppearance appearance)
        {
            this.DoubleBuffered = true;
            this.darkLogo = paths.TryLoadLogo(false);
            this.lightLogo = paths.TryLoadLogo(true);
            this.darkBackground = paths.TryLoadBackground(false);
            this.lightBackground = paths.TryLoadBackground(true);
            this.frontendDirectory = paths.FrontendDirectory;
            this.languageDirectory = paths.LanguageDirectory;
            this.light = appearance.IsLight;
            this.interfaceScale = appearance.InterfaceScale;
            this.language = appearance.Language;
            this.BackColor = LauncherAppearance.BackgroundFor(light);
            this.status = SplashMessage.Step("starting");
            this.detail = NoDetail;
            this.spinnerRaster = new CometSpinnerRaster();
            this.mergedRaster = new CometSpinnerRaster();
            this.timer = new System.Windows.Forms.Timer();
            this.timer.Interval = 16;
            this.timer.Tick += delegate
            {
                if (exiting)
                {
                    exitProgress = Math.Min(1.0f, (float)exitStopwatch.Elapsed.TotalMilliseconds / ExitDurationMilliseconds);
                }
                if (spinnerBounds.IsEmpty)
                {
                    Invalidate();
                }
                else
                {
                    Invalidate(spinnerBounds);
                }
            };
            this.timer.Start();
            this.rotation = new SplashRotation(() => failed || exiting || startedAt == 0 ? (long?)null : startedAt + RevealDelayMilliseconds + StatusAfterLogoMilliseconds, CurrentUnixMilliseconds, delegate
            {
                status = rotation.Current;
                Render();
            });
            this.rotation.Start();
        }

        public bool UsesWebView
        {
            get { return webReady; }
        }

        public async Task AttachWebViewAsync(CoreWebView2Environment environment)
        {
            string page = webView == null && environment != null ? SplashPage.Build(frontendDirectory) : null;
            if (page == null)
            {
                return;
            }

            WebView2 candidate = new WebView2();
            candidate.DefaultBackgroundColor = LauncherAppearance.BackgroundFor(light);
            candidate.Dock = DockStyle.Fill;
            webView = candidate;
            Controls.Add(candidate);
            try
            {
                await candidate.EnsureCoreWebView2Async(environment);
                CoreWebView2 core = candidate.CoreWebView2;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.AreDefaultScriptDialogsEnabled = false;
                core.Settings.AreBrowserAcceleratorKeysEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.IsZoomControlEnabled = false;
                core.Settings.IsPinchZoomEnabled = false;
                core.Settings.IsSwipeNavigationEnabled = false;
                core.Settings.IsBuiltInErrorPageEnabled = false;
                core.AddWebResourceRequestedFilter(SplashPage.Origin + "/*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += delegate(object sender, CoreWebView2WebResourceRequestedEventArgs e)
                {
                    e.Response = SplashPage.Respond(environment, frontendDirectory, page, e.Request);
                };
                core.NavigationStarting += delegate(object sender, CoreWebView2NavigationStartingEventArgs e)
                {
                    if (!string.Equals(e.Uri, SplashPage.PageUri, StringComparison.Ordinal))
                    {
                        e.Cancel = true;
                    }
                };
                core.NewWindowRequested += delegate(object sender, CoreWebView2NewWindowRequestedEventArgs e)
                {
                    e.Handled = true;
                };
                core.ProcessFailed += delegate
                {
                    BeginInvoke(new MethodInvoker(DetachWebView));
                };

                TaskCompletionSource<bool> loaded = new TaskCompletionSource<bool>();
                core.NavigationCompleted += delegate(object sender, CoreWebView2NavigationCompletedEventArgs e)
                {
                    loaded.TrySetResult(e.IsSuccess);
                };
                core.Navigate(SplashPage.PageUri);
                Task finished = await Task.WhenAny(loaded.Task, Task.Delay(TimeSpan.FromSeconds(10)));
                if (finished != loaded.Task || !loaded.Task.Result)
                {
                    throw new InvalidOperationException("The splash page did not load.");
                }
                string styled = await core.ExecuteScriptAsync("!!(window.soaiLauncherSplash&&window.soaiLauncherSplash.isStyled())");
                if (!string.Equals(styled, "true", StringComparison.Ordinal) || webView != candidate)
                {
                    throw new InvalidOperationException("The splash page styles did not load.");
                }
                webReady = true;
                timer.Stop();
                candidate.BringToFront();
                Render();
            }
            catch (Exception)
            {
                DetachWebView();
            }
        }

        public void DetachWebView()
        {
            WebView2 retired = webView;
            if (retired == null)
            {
                return;
            }
            webView = null;
            webReady = false;
            Controls.Remove(retired);
            try
            {
                retired.Dispose();
            }
            catch
            {
            }
            timer.Start();
            Invalidate();
        }

        public void Reveal()
        {
            if (startedAt == 0)
            {
                startedAt = CurrentUnixMilliseconds();
            }
            Render();
        }

        public void SetAppearance(LauncherAppearance appearance, bool lightTheme)
        {
            light = lightTheme;
            interfaceScale = appearance.InterfaceScale;
            language = appearance.Language;
            BackColor = LauncherAppearance.BackgroundFor(lightTheme);
            if (webView != null)
            {
                webView.DefaultBackgroundColor = BackColor;
            }
            Render();
        }

        public void SetStatus(SplashMessage message, params SplashMessage[] notices)
        {
            if (failed)
            {
                return;
            }
            ApplyMessages(message, notices);
            Render();
        }

        public void ShowFailure(SplashMessage heading, params SplashMessage[] reasons)
        {
            if (!failed)
            {
                failed = true;
                failedAt = CurrentUnixMilliseconds();
            }
            ApplyMessages(heading, reasons);
            Render();
        }

        public void Restart(SplashMessage message, params SplashMessage[] notices)
        {
            TaskCompletionSource<bool> pendingExit = exitCompletion;
            if (pendingExit != null && !pendingExit.Task.IsCompleted)
            {
                pendingExit.TrySetCanceled();
            }
            failed = false;
            exiting = false;
            exitProgress = 0.0f;
            exitStopwatch = null;
            exitCompletion = null;
            caption = null;
            previousCaption = null;
            rotation.Forget();
            ApplyMessages(message, notices);
            if (startedAt != 0)
            {
                startedAt = CurrentUnixMilliseconds();
            }
            if (!webReady)
            {
                timer.Start();
            }
            Render();
        }

        public async Task ExitAsync(CancellationToken token)
        {
            if (failed)
            {
                throw new InvalidOperationException("A failed launcher splash cannot exit as a successful startup.");
            }
            if (webReady)
            {
                try
                {
                    if (await TryExitWebViewAsync(token))
                    {
                        return;
                    }
                }
                catch (Exception)
                {
                    token.ThrowIfCancellationRequested();
                }
                DetachWebView();
            }
            BeginNativeExit();
            TaskCompletionSource<bool> completion = exitCompletion;
            using (token.Register(delegate { completion.TrySetCanceled(); }))
            {
                await completion.Task;
            }
        }

        private async Task<bool> TryExitWebViewAsync(CancellationToken token)
        {
            CoreWebView2 core = webView == null ? null : webView.CoreWebView2;
            if (core == null)
            {
                return false;
            }
            string started = await core.ExecuteScriptAsync("!!(window.soaiLauncherSplash&&window.soaiLauncherSplash.beginExit())");
            if (!string.Equals(started, "true", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }
            DateTime deadline = DateTime.UtcNow.AddMilliseconds(ExitDurationMilliseconds + 1500);
            while (DateTime.UtcNow < deadline)
            {
                token.ThrowIfCancellationRequested();
                string state = await core.ExecuteScriptAsync("window.soaiLauncherSplash&&window.soaiLauncherSplash.exitState()");
                if (string.Equals(state, "\"completed\"", StringComparison.Ordinal))
                {
                    return true;
                }
                if (string.Equals(state, "\"failed\"", StringComparison.Ordinal))
                {
                    return false;
                }
                await Task.Delay(16, token);
            }
            return false;
        }

        private void BeginNativeExit()
        {
            if (exitCompletion != null)
            {
                return;
            }
            exitCompletion = new TaskCompletionSource<bool>();
            exiting = true;
            exitProgress = 0.0f;
            exitStopwatch = Stopwatch.StartNew();
            timer.Start();
            Invalidate();
        }

        public string BuildBootHandoffScript()
        {
            Dictionary<string, object> handoff = new Dictionary<string, object>();
            handoff["startedAt"] = startedAt;
            return "(function(){'use strict';var handoff=Object.freeze(" + Serializer.Serialize(handoff) + ");" +
                "try{Object.defineProperty(window,'soaiDesktopLauncherBoot',{value:handoff,writable:false,configurable:false});}catch(e){}})();";
        }

        private void ApplyMessages(SplashMessage message, SplashMessage[] lines)
        {
            SplashMessage[] next = lines ?? NoDetail;
            bool detailChanged = next.Length != detail.Length;
            for (int index = 0; !detailChanged && index < next.Length; index++)
            {
                detailChanged = !next[index].SameAs(detail[index]);
            }
            if (detailChanged)
            {
                detailChangedAt = CurrentUnixMilliseconds();
            }
            rotation.Show(message ?? SplashMessage.Step("starting"), CurrentUnixMilliseconds());
            status = rotation.Current;
            detail = next;
        }

        private static long CurrentUnixMilliseconds()
        {
            return (long)(DateTime.UtcNow - UnixEpoch).TotalMilliseconds;
        }

        private void Render()
        {
            if (!webReady || webView == null || webView.CoreWebView2 == null)
            {
                Invalidate();
                return;
            }
            List<object> lines = new List<object>();
            foreach (SplashMessage line in detail)
            {
                lines.Add(line.ToState());
            }
            Dictionary<string, object> state = new Dictionary<string, object>();
            state["theme"] = light ? "light" : "dark";
            state["interfaceScale"] = interfaceScale;
            state["language"] = language;
            state["startedAt"] = startedAt;
            state["failed"] = failed;
            state["status"] = status.ToState();
            state["detail"] = lines;
            try
            {
                webView.CoreWebView2.ExecuteScriptAsync("window.soaiLauncherSplash&&window.soaiLauncherSplash.render(" + Serializer.Serialize(state) + ");");
            }
            catch (Exception)
            {
            }
        }

        private SplashCatalog ResolveCatalog()
        {
            if (!string.Equals(catalogRequest, language, StringComparison.Ordinal))
            {
                string requested = language;
                string directory = languageDirectory;
                catalogRequest = requested;
                ThreadPool.QueueUserWorkItem(delegate
                {
                    SplashCatalog resolved = SplashCatalog.Load(directory, requested);
                    try
                    {
                        BeginInvoke(new MethodInvoker(delegate
                        {
                            if (string.Equals(catalogRequest, requested, StringComparison.Ordinal))
                            {
                                catalog = resolved;
                                Invalidate();
                            }
                        }));
                    }
                    catch (InvalidOperationException)
                    {
                    }
                });
            }
            return catalog;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (webReady)
            {
                return;
            }
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            float px = ResolveDeviceScale(g);
            PaintBackground(g, light ? lightBackground : darkBackground, px);
            if (startedAt == 0)
            {
                spinnerBounds = Rectangle.Empty;
                return;
            }

            SplashPalette palette = SplashPalette.For(light);
            SplashCatalog messages = ResolveCatalog();
            long now = CurrentUnixMilliseconds();
            float scale = Math.Max(0.5f, interfaceScale / 100.0f);
            float viewportWidth = ClientSize.Width / px / scale;
            float spinnerSize = Clamp(0.17f * viewportWidth, 44.0f, 92.0f) * px;
            float unit = spinnerSize / LogoUnits;
            float lineHeight = CaptionPixels * CaptionLeading * px;
            long logoAt = startedAt + RevealDelayMilliseconds;
            long statusAt = logoAt + StatusAfterLogoMilliseconds;
            if (failed)
            {
                logoAt = Math.Min(logoAt, failedAt);
                statusAt = Math.Min(statusAt, failedAt);
            }
            float sinceStart = now - startedAt;
            float sinceLogo = now - logoAt;
            float sinceStatus = now - statusAt;
            float exitEased = exiting ? Bezier(0.0f, 0.0f, 0.58f, 1.0f, exitProgress) : 0.0f;
            float opacity = 1.0f - exitEased;
            float settle = Bezier(0.4f, 0.0f, 0.1f, 1.0f, sinceLogo / MarkMilliseconds);
            float stageOffset = (LogoTop * unit - LogoBottom * unit - StatusGap * unit - lineHeight) / 2.0f * settle;
            PointF ring = new PointF(ClientSize.Width / 2.0f + LockupOffsetX * unit * settle, ClientSize.Height / 2.0f + stageOffset - ExitRisePixels * px * exitEased);
            float failure = failed ? 1.0f - EaseOut((now - failedAt) / FailureFadeMilliseconds) : 1.0f;
            float ringReveal = Bezier(0.4f, 0.0f, 0.2f, 1.0f, sinceLogo / RingMilliseconds);
            float angle = sinceStart % SpinnerPeriodMilliseconds / SpinnerPeriodMilliseconds * 360.0f;

            DrawLogo(g, light && lightLogo != null ? lightLogo : darkLogo, ring, unit, spinnerSize, sinceLogo, ringReveal, opacity);
            RectangleF spinnerBox = new RectangleF(ring.X - spinnerSize / 2.0f, ring.Y - spinnerSize / 2.0f, spinnerSize, spinnerSize);
            float ringStroke = Math.Max(2.0f * px, spinnerSize * 0.05f);
            DrawRotated(g, spinnerRaster.Resolve(spinnerSize, ringStroke, palette), spinnerBox, angle, opacity * failure * EaseOut(sinceStart / SpinnerFadeMilliseconds) * (1.0f - ringReveal));
            DrawRotated(g, mergedRaster.ResolveBand(spinnerSize, RingMiddle * unit, RingWidth * unit, palette.MergedComet), spinnerBox, angle, opacity * failure * 0.4f * ringReveal);

            float captionTop = ClientSize.Height / 2.0f + stageOffset + (LogoBottom + StatusGap) * unit - ExitRisePixels * px * exitEased;
            float statusReveal = sinceStatus < 0 ? 0.0f : EaseOut(sinceStatus / StatusMilliseconds);
            float statusRise = StatusGap * 0.6f * unit * (1.0f - Bezier(0.16f, 1.0f, 0.3f, 1.0f, sinceStatus / StatusMilliseconds));
            bool settled = sinceLogo > MarkMilliseconds * 1.3f && sinceStatus > StatusMilliseconds && !exiting;
            if (messages != null)
            {
                settled &= PaintStatus(g, messages, palette, now, sinceStatus >= 0, captionTop - statusRise, lineHeight, opacity * statusReveal, px, unit, viewportWidth);
            }
            spinnerBounds = settled && !failed ? Rectangle.Inflate(Rectangle.Round(spinnerBox), 2, 2) : Rectangle.Empty;
            if (settled && failed && now - failedAt > FailureFadeMilliseconds)
            {
                timer.Stop();
            }
            if (exiting && exitProgress >= 1.0f && exitCompletion != null)
            {
                timer.Stop();
                exitStopwatch.Stop();
                exitCompletion.TrySetResult(true);
            }
        }

        private bool PaintStatus(Graphics g, SplashCatalog messages, SplashPalette palette, long now, bool revealed, float top, float lineHeight, float opacity, float px, float unit, float viewportWidth)
        {
            string desired = messages.Caption(status);
            if (!string.Equals(desired, caption, StringComparison.Ordinal))
            {
                if (!revealed || caption == null)
                {
                    caption = desired;
                    previousCaption = null;
                    captionChangedAt = 0;
                }
                else if (failed || now - captionChangedAt >= StepDwellMilliseconds)
                {
                    previousCaption = caption;
                    caption = desired;
                    captionChangedAt = now;
                }
            }
            float maxWidth = (failed ? Math.Min(0.9f * viewportWidth, 560.0f) : Math.Min(0.78f * viewportWidth, 520.0f)) * px;
            float centerX = ClientSize.Width / 2.0f;
            float sinceChange = now - captionChangedAt;
            bool settled = string.Equals(desired, caption, StringComparison.Ordinal) && (captionChangedAt == 0 || sinceChange > StepMilliseconds * 1.3f);
            using (Font captionFont = new Font(CaptionFamily, CaptionPixels * px, FontStyle.Regular, GraphicsUnit.Pixel))
            {
                float tracking = messages.Tracked ? CaptionPixels * CaptionTracking * px : 0.0f;
                float shift = CaptionPixels * px * 0.45f;
                if (captionChangedAt != 0 && sinceChange < StepMilliseconds && previousCaption != null)
                {
                    float leaving = Bezier(0.42f, 0.0f, 1.0f, 1.0f, sinceChange / (StepMilliseconds * 0.6f));
                    DrawCaption(g, previousCaption, captionFont, Fade(palette.Status, opacity * (1.0f - leaving)), centerX, top + shift * leaving, lineHeight, tracking, maxWidth, messages.RightToLeft);
                }
                float entering = captionChangedAt == 0 ? 1.0f : (sinceChange - StepMilliseconds * 0.3f) / StepMilliseconds;
                Color color = failed ? palette.Failure : palette.Status;
                DrawCaption(g, caption, captionFont, Fade(color, opacity * Bezier(0.42f, 0.0f, 0.58f, 1.0f, entering)), centerX, top - shift * (1.0f - Bezier(0.16f, 1.0f, 0.3f, 1.0f, entering)), lineHeight, tracking, maxWidth, messages.RightToLeft);
            }
            if (detail.Length == 0)
            {
                return settled;
            }
            List<string> paragraphs = new List<string>();
            foreach (SplashMessage line in detail)
            {
                paragraphs.Add(messages.Translate(line));
            }
            float detailProgress = (now - detailChangedAt - StepMilliseconds * 0.6f) / StepMilliseconds;
            float detailRise = DetailPixels * px * 0.45f * (1.0f - Bezier(0.16f, 1.0f, 0.3f, 1.0f, detailProgress));
            float detailTop = top + lineHeight + StatusGap * 0.3f * unit - detailRise;
            using (Font detailFont = new Font(CaptionFamily, DetailPixels * px, FontStyle.Regular, GraphicsUnit.Pixel))
            using (SolidBrush brush = new SolidBrush(Fade(palette.Detail, opacity * Bezier(0.42f, 0.0f, 0.58f, 1.0f, detailProgress))))
            using (StringFormat format = new StringFormat())
            {
                format.Alignment = StringAlignment.Center;
                format.LineAlignment = StringAlignment.Near;
                if (messages.RightToLeft)
                {
                    format.FormatFlags |= StringFormatFlags.DirectionRightToLeft;
                }
                g.DrawString(string.Join("\n\n", paragraphs.ToArray()), detailFont, brush, new RectangleF(centerX - maxWidth / 2.0f, detailTop, maxWidth, Math.Max(lineHeight, ClientSize.Height - detailTop)), format);
            }
            return settled && detailProgress > 1.0f;
        }

        private void DrawLogo(Graphics g, Image logo, PointF ring, float unit, float spinnerSize, float sinceLogo, float ringReveal, float opacity)
        {
            if (logo == null || sinceLogo < 0)
            {
                return;
            }
            if (sinceLogo > MarkMilliseconds * 1.3f)
            {
                using (Matrix placement = MarkTransform(ring, unit, 0.0f, 1.0f))
                {
                    DrawLogoSlice(g, logo, placement, null, opacity);
                }
                return;
            }
            using (Region ringRegion = Annulus(CounterRadius, GlyphClearance))
            using (Region coreRegion = Annulus(0.0f, CounterRadius))
            {
                using (Matrix placement = MarkTransform(ring, unit, 0.0f, 1.0f))
                {
                    DrawLogoSlice(g, logo, placement, ringRegion, opacity * ringReveal);
                }
                float core = MarkProgress(sinceLogo, 300.0f);
                using (Matrix placement = MarkTransform(ring, unit, 0.0f, 0.72f + 0.28f * core))
                {
                    DrawLogoSlice(g, logo, placement, coreRegion, opacity * MarkFade(sinceLogo, 300.0f));
                }
            }
            DrawSideMarks(g, logo, ring, unit, spinnerSize, sinceLogo, opacity);
        }

        private void DrawSideMarks(Graphics g, Image logo, PointF ring, float unit, float spinnerSize, float sinceLogo, float opacity)
        {
            float left = ring.X - RingCenterX * unit - MarkTravel * unit;
            float top = ring.Y - RingCenterY * unit;
            int width = (int)Math.Ceiling((LogoWidth + MarkTravel * 2.0f) * unit) + 2;
            int height = (int)Math.Ceiling(LogoHeight * unit) + 2;
            if (markLayer == null || markLayer.Width != width || markLayer.Height != height)
            {
                if (markLayer != null)
                {
                    markLayer.Dispose();
                }
                markLayer = new Bitmap(width, height, PixelFormat.Format32bppPArgb);
            }
            PointF origin = new PointF(ring.X - left, ring.Y - top);
            using (Graphics layer = Graphics.FromImage(markLayer))
            using (Region startRegion = new Region(new RectangleF(0.0f, 0.0f, StartEdge, LogoHeight)))
            using (Region endRegion = new Region(new RectangleF(StartEdge, 0.0f, LogoWidth - StartEdge, LogoHeight)))
            {
                layer.Clear(Color.Transparent);
                layer.InterpolationMode = InterpolationMode.HighQualityBicubic;
                layer.PixelOffsetMode = PixelOffsetMode.HighQuality;
                using (Region clearance = Annulus(0.0f, GlyphClearance))
                {
                    endRegion.Exclude(clearance);
                }
                float start = MarkProgress(sinceLogo, 0.0f);
                float end = MarkProgress(sinceLogo, 80.0f);
                using (Matrix placement = MarkTransform(origin, unit, MarkTravel * unit * (1.0f - start), 0.94f + 0.06f * start))
                {
                    DrawLogoSlice(layer, logo, placement, startRegion, MarkFade(sinceLogo, 0.0f));
                }
                using (Matrix placement = MarkTransform(origin, unit, -MarkTravel * unit * (1.0f - end), 0.94f + 0.06f * end))
                {
                    DrawLogoSlice(layer, logo, placement, endRegion, MarkFade(sinceLogo, 80.0f));
                }
            }
            ClearSpinnerWell(markLayer, origin, spinnerSize / 2.0f);
            DrawImageWithOpacity(g, markLayer, new RectangleF(left, top, width, height), opacity);
        }

        private static void ClearSpinnerWell(Bitmap layer, PointF center, float radius)
        {
            Rectangle area = Rectangle.Intersect(
                new Rectangle(0, 0, layer.Width, layer.Height),
                Rectangle.FromLTRB((int)Math.Floor(center.X - radius - 1.0f), (int)Math.Floor(center.Y - radius - 1.0f), (int)Math.Ceiling(center.X + radius + 1.0f), (int)Math.Ceiling(center.Y + radius + 1.0f)));
            if (area.Width <= 0 || area.Height <= 0)
            {
                return;
            }
            BitmapData data = layer.LockBits(new Rectangle(0, 0, layer.Width, layer.Height), ImageLockMode.ReadWrite, PixelFormat.Format32bppPArgb);
            try
            {
                int[] pixels = new int[area.Width];
                for (int row = 0; row < area.Height; row++)
                {
                    IntPtr line = new IntPtr(data.Scan0.ToInt64() + (long)(area.Top + row) * data.Stride + area.Left * 4L);
                    Marshal.Copy(line, pixels, 0, pixels.Length);
                    double vertical = area.Top + row + 0.5 - center.Y;
                    for (int column = 0; column < area.Width; column++)
                    {
                        double horizontal = area.Left + column + 0.5 - center.X;
                        double keep = Math.Max(0.0, Math.Min(1.0, Math.Sqrt(horizontal * horizontal + vertical * vertical) - radius + 0.5));
                        if (keep >= 1.0)
                        {
                            continue;
                        }
                        int pixel = pixels[column];
                        int alpha = (int)Math.Round(((pixel >> 24) & 255) * keep);
                        int red = (int)Math.Round(((pixel >> 16) & 255) * keep);
                        int green = (int)Math.Round(((pixel >> 8) & 255) * keep);
                        int blue = (int)Math.Round((pixel & 255) * keep);
                        pixels[column] = (alpha << 24) | (red << 16) | (green << 8) | blue;
                    }
                    Marshal.Copy(pixels, 0, line, pixels.Length);
                }
            }
            finally
            {
                layer.UnlockBits(data);
            }
        }

        private static Matrix MarkTransform(PointF ring, float unit, float travel, float scale)
        {
            Matrix placement = new Matrix();
            placement.Translate(ring.X + travel, ring.Y);
            placement.Scale(unit * scale, unit * scale);
            placement.Translate(-RingCenterX, -RingCenterY);
            return placement;
        }

        private static Region Annulus(float inner, float outer)
        {
            using (GraphicsPath path = new GraphicsPath())
            {
                path.AddEllipse(RingCenterX - outer, RingCenterY - outer, outer * 2.0f, outer * 2.0f);
                if (inner > 0.0f)
                {
                    path.AddEllipse(RingCenterX - inner, RingCenterY - inner, inner * 2.0f, inner * 2.0f);
                }
                return new Region(path);
            }
        }

        private static void DrawLogoSlice(Graphics g, Image logo, Matrix placement, Region slice, float opacity)
        {
            if (opacity <= 0.001f)
            {
                return;
            }
            GraphicsState state = g.Save();
            try
            {
                using (Matrix world = g.Transform)
                {
                    world.Multiply(placement, MatrixOrder.Prepend);
                    g.ResetTransform();
                    if (slice != null)
                    {
                        using (Region clip = slice.Clone())
                        {
                            clip.Transform(world);
                            g.SetClip(clip, CombineMode.Intersect);
                        }
                    }
                    DrawImagePoints(g, logo, Corners(new RectangleF(0.0f, 0.0f, LogoWidth, LogoHeight), world), opacity);
                }
            }
            finally
            {
                g.Restore(state);
            }
        }

        private static void DrawRotated(Graphics g, Image image, RectangleF box, float angle, float opacity)
        {
            if (opacity <= 0.001f)
            {
                return;
            }
            GraphicsState state = g.Save();
            try
            {
                g.TranslateTransform(box.Left + box.Width / 2.0f, box.Top + box.Height / 2.0f);
                g.RotateTransform(angle);
                DrawImageWithOpacity(g, image, new RectangleF(-box.Width / 2.0f, -box.Height / 2.0f, box.Width, box.Height), opacity);
            }
            finally
            {
                g.Restore(state);
            }
        }

        private static void DrawCaption(Graphics g, string text, Font font, Color color, float centerX, float top, float lineHeight, float tracking, float maxWidth, bool rightToLeft)
        {
            if (string.IsNullOrEmpty(text) || color.A == 0)
            {
                return;
            }
            using (SolidBrush brush = new SolidBrush(color))
            using (StringFormat format = (StringFormat)StringFormat.GenericTypographic.Clone())
            {
                format.FormatFlags |= StringFormatFlags.MeasureTrailingSpaces;
                float textTop = top + (lineHeight - font.GetHeight(g)) / 2.0f;
                List<string> glyphs = new List<string>();
                List<float> advances = new List<float>();
                float width = 0.0f;
                TextElementEnumerator elements = StringInfo.GetTextElementEnumerator(text);
                while (elements.MoveNext())
                {
                    string glyph = elements.GetTextElement();
                    float advance = g.MeasureString(glyph, font, PointF.Empty, format).Width;
                    glyphs.Add(glyph);
                    advances.Add(advance);
                    width += advance + (glyphs.Count > 1 ? tracking : 0.0f);
                }
                if (tracking <= 0.0f || rightToLeft || width > maxWidth)
                {
                    format.Alignment = StringAlignment.Center;
                    if (rightToLeft)
                    {
                        format.FormatFlags |= StringFormatFlags.DirectionRightToLeft;
                    }
                    g.DrawString(text, font, brush, new RectangleF(centerX - maxWidth / 2.0f, textTop, maxWidth, lineHeight * 3.0f), format);
                    return;
                }
                float x = centerX - width / 2.0f;
                for (int index = 0; index < glyphs.Count; index++)
                {
                    g.DrawString(glyphs[index], font, brush, x, textTop, format);
                    x += advances[index] + tracking;
                }
            }
        }

        private void PaintBackground(Graphics g, Image background, float px)
        {
            Rectangle area = ClientRectangle;
            if (area.Width <= 0 || area.Height <= 0)
            {
                return;
            }
            if (background == null)
            {
                using (SolidBrush brush = new SolidBrush(LauncherAppearance.BackgroundFor(light)))
                {
                    g.FillRectangle(brush, area);
                }
                return;
            }
            using (TextureBrush brush = new TextureBrush(background, WrapMode.Tile))
            {
                brush.ScaleTransform(32.0f * px / background.Width, area.Height / (float)background.Height, MatrixOrder.Append);
                g.FillRectangle(brush, area);
            }
        }

        private float ResolveDeviceScale(Graphics g)
        {
            try
            {
                if (IsHandleCreated)
                {
                    uint dpi = GetDpiForWindow(Handle);
                    if (dpi > 0)
                    {
                        return dpi / 96.0f;
                    }
                }
            }
            catch (EntryPointNotFoundException)
            {
            }
            catch (DllNotFoundException)
            {
            }
            return Math.Max(1.0f, g.DpiX / 96.0f);
        }

        [DllImport("user32.dll")]
        private static extern uint GetDpiForWindow(IntPtr window);

        private static FontFamily ResolveFontFamily()
        {
            try
            {
                return new FontFamily("SoAIType");
            }
            catch (ArgumentException)
            {
                return new FontFamily("Segoe UI");
            }
        }

        private static float MarkProgress(float sinceLogo, float delay)
        {
            return Bezier(0.16f, 1.0f, 0.3f, 1.0f, (sinceLogo - delay) / MarkMilliseconds);
        }

        private static float MarkFade(float sinceLogo, float delay)
        {
            return EaseOut((sinceLogo - delay) / MarkFadeMilliseconds);
        }

        private static Color Fade(Color color, float opacity)
        {
            return Color.FromArgb((int)Math.Round(color.A * Clamp(opacity, 0.0f, 1.0f)), color);
        }

        private static float Clamp(float value, float minimum, float maximum)
        {
            return Math.Max(minimum, Math.Min(maximum, value));
        }

        private static float EaseOut(float value)
        {
            return Bezier(0.0f, 0.0f, 0.58f, 1.0f, value);
        }

        private static float Bezier(float x1, float y1, float x2, float y2, float progress)
        {
            float t = Clamp(progress, 0.0f, 1.0f);
            if (t <= 0.0f || t >= 1.0f)
            {
                return t;
            }
            float u = t;
            for (int iteration = 0; iteration < 8; iteration++)
            {
                float x = BezierAxis(x1, x2, u) - t;
                float slope = 3.0f * (1.0f - u) * (1.0f - u) * x1 + 6.0f * (1.0f - u) * u * (x2 - x1) + 3.0f * u * u * (1.0f - x2);
                if (Math.Abs(x) < 0.0001f || Math.Abs(slope) < 0.000001f)
                {
                    break;
                }
                u = Clamp(u - x / slope, 0.0f, 1.0f);
            }
            return BezierAxis(y1, y2, u);
        }

        private static float BezierAxis(float first, float second, float u)
        {
            float inverse = 1.0f - u;
            return 3.0f * inverse * inverse * u * first + 3.0f * inverse * u * u * second + u * u * u;
        }

        private static void DrawImageWithOpacity(Graphics g, Image image, RectangleF rect, float opacity)
        {
            GraphicsState state = g.Save();
            try
            {
                using (Matrix world = g.Transform)
                {
                    g.ResetTransform();
                    DrawImagePoints(g, image, Corners(rect, world), opacity);
                }
            }
            finally
            {
                g.Restore(state);
            }
        }

        private static PointF[] Corners(RectangleF rect, Matrix world)
        {
            PointF[] corners = new PointF[] { new PointF(rect.Left, rect.Top), new PointF(rect.Right, rect.Top), new PointF(rect.Left, rect.Bottom) };
            world.TransformPoints(corners);
            return corners;
        }

        private static void DrawImagePoints(Graphics g, Image image, PointF[] destination, float opacity)
        {
            RectangleF source = new RectangleF(0.0f, 0.0f, image.Width, image.Height);
            using (ImageAttributes attributes = new ImageAttributes())
            {
                ColorMatrix matrix = new ColorMatrix();
                matrix.Matrix33 = Clamp(opacity, 0.0f, 1.0f);
                attributes.SetColorMatrix(matrix, ColorMatrixFlag.Default, ColorAdjustType.Bitmap);
                g.DrawImage(image, destination, source, GraphicsUnit.Pixel, attributes);
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (exitCompletion != null && !exitCompletion.Task.IsCompleted)
                {
                    exitCompletion.TrySetCanceled();
                }
                timer.Dispose();
                rotation.Dispose();
                spinnerRaster.Dispose();
                mergedRaster.Dispose();
                foreach (Image image in new Image[] { darkLogo, lightLogo, darkBackground, lightBackground, markLayer })
                {
                    if (image != null)
                    {
                        image.Dispose();
                    }
                }
            }
            base.Dispose(disposing);
        }
    }
}
