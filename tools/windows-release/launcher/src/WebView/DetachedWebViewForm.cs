// SoAI Windows launcher DetachedWebViewForm [DetachedWebViewForm.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Drawing;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class DetachedWebViewForm : Form
    {
        private bool hiddenUntilContent;

        private bool lightTheme;

        public DetachedWebViewForm(Icon icon, bool light)
        {
            lightTheme = light;
            Text = "SoAI";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(860, 620);
            Size = new Size(1120, 760);
            BackColor = LauncherAppearance.BackgroundFor(light);
            try
            {
                if (icon != null)
                {
                    Icon = (Icon)icon.Clone();
                }
            }
            catch
            {
            }

            WebView = new WebView2();
            WebView.Dock = DockStyle.Fill;
            WebView.DefaultBackgroundColor = LauncherAppearance.BackgroundFor(light);
            Controls.Add(WebView);
            HandleCreated += delegate { LauncherAppearance.ApplyToWindow(this, lightTheme); };
        }

        public WebView2 WebView { get; private set; }

        public bool HiddenUntilContent
        {
            get { return hiddenUntilContent; }
        }

        public async Task InitializeAsync(CoreWebView2Environment environment)
        {
            await WebView.EnsureCoreWebView2Async(environment);
        }

        public void ShowHidden()
        {
            hiddenUntilContent = true;
            Opacity = 0.0;
            ShowInTaskbar = false;
            Show();
        }

        public void Reveal()
        {
            if (!hiddenUntilContent || IsDisposed)
            {
                return;
            }
            hiddenUntilContent = false;
            Opacity = 1.0;
            ShowInTaskbar = true;
            WindowState = FormWindowState.Normal;
            Show();
            Activate();
        }

        public void ApplyTheme(bool light)
        {
            if (IsDisposed)
            {
                return;
            }
            lightTheme = light;
            LauncherAppearance.ApplyToWindow(this, light);
            WebView.DefaultBackgroundColor = LauncherAppearance.BackgroundFor(light);
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            FullScreenMode.Set(this, false);
            base.OnFormClosing(e);
        }
    }
}
