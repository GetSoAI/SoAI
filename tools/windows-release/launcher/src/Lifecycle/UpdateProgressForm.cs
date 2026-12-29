// SoAI Windows launcher UpdateProgressForm [UpdateProgressForm.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class UpdateProgressForm : Form
    {
        private static readonly TimeSpan MaximumLifetime = TimeSpan.FromHours(3);
        private static readonly TimeSpan ReopenGracePeriod = TimeSpan.FromMinutes(2);

        private readonly string installRoot;
        private readonly string launcherPath;
        private readonly string targetVersion;
        private readonly SplashView splash;
        private readonly System.Windows.Forms.Timer poll;
        private readonly DateTime deadlineUtc;
        private DateTime? reopenedAtUtc;
        private bool refreshing;

        public UpdateProgressForm(string installRoot, string targetVersion)
        {
            this.installRoot = installRoot;
            this.launcherPath = Path.Combine(installRoot, "soai.exe");
            this.targetVersion = targetVersion;
            this.deadlineUtc = DateTime.UtcNow + MaximumLifetime;
            LauncherPaths assets = LauncherPaths.ForAssetDirectory(AppDomain.CurrentDomain.BaseDirectory);
            LauncherAppearance appearance = LauncherAppearance.Load(LauncherPaths.UserStateDirectory);
            bool light = appearance.IsLight;

            Text = "SoAI update";
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.Dpi;
            Size = new Size(760, 540);
            MinimumSize = Size;
            MaximizeBox = false;
            BackColor = LauncherAppearance.BackgroundFor(light);
            Icon = assets.TryLoadIcon();
            HandleCreated += delegate { LauncherAppearance.ApplyToWindow(this, light); };

            splash = new SplashView(assets, appearance);
            splash.Dock = DockStyle.Fill;
            Controls.Add(splash);
            splash.SendToBack();
            ShowProgress(TransactionIsPending());

            poll = new System.Windows.Forms.Timer();
            poll.Interval = 1000;
            poll.Tick += async delegate { await RefreshProgressAsync(); };
            Shown += delegate
            {
                splash.Reveal();
                poll.Start();
            };
        }

        private async Task RefreshProgressAsync()
        {
            if (refreshing || IsDisposed)
            {
                return;
            }
            refreshing = true;
            try
            {
                DateTime now = DateTime.UtcNow;
                if (now >= deadlineUtc
                    || (reopenedAtUtc.HasValue && (LauncherWindowIsVisible() || now - reopenedAtUtc.Value >= ReopenGracePeriod)))
                {
                    poll.Stop();
                    Close();
                    return;
                }
                if (reopenedAtUtc.HasValue)
                {
                    return;
                }
                bool pending = TransactionIsPending();
                ShowProgress(pending);
                if (pending)
                {
                    return;
                }
                EndpointInfo endpoint = await DiscoveryProbe.TryResolveAsync(CancellationToken.None);
                if (endpoint == null || !await HealthProbe.IsReadyAsync(endpoint, CancellationToken.None) || IsDisposed)
                {
                    return;
                }
                reopenedAtUtc = DateTime.UtcNow;
                if (LauncherWindowIsVisible())
                {
                    return;
                }
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = launcherPath;
                startInfo.Arguments = LauncherCommand.AfterUpdateArgument;
                startInfo.WorkingDirectory = installRoot;
                startInfo.UseShellExecute = false;
                using (Process.Start(startInfo))
                {
                }
            }
            catch (Exception exception)
            {
                poll.Stop();
                splash.ShowFailure(SplashMessage.Failure("reopen"), SplashMessage.Failure("startFromShortcut"), SplashMessage.Literal(exception.Message));
            }
            finally
            {
                refreshing = false;
            }
        }

        private void ShowProgress(bool pending)
        {
            if (pending)
            {
                splash.SetStatus(SplashMessage.Step("installingUpdate", "version", targetVersion), SplashMessage.Notice("reopen"), SplashMessage.Notice("duration"));
                return;
            }
            splash.SetStatus(SplashMessage.Step("openingUpdate", "version", targetVersion), SplashMessage.Notice("reopen"));
        }

        private bool TransactionIsPending()
        {
            try
            {
                return Directory.GetDirectories(installRoot, ".soai_update_transaction_*").Length > 0;
            }
            catch (IOException)
            {
                return false;
            }
            catch (UnauthorizedAccessException)
            {
                return false;
            }
        }

        private bool LauncherWindowIsVisible()
        {
            int currentProcessId;
            using (Process current = Process.GetCurrentProcess())
            {
                currentProcessId = current.Id;
            }
            foreach (Process candidate in Process.GetProcessesByName("soai"))
            {
                using (candidate)
                {
                    try
                    {
                        IntPtr window = candidate.MainWindowHandle;
                        if (candidate.Id == currentProcessId || window == IntPtr.Zero || !IsWindowVisible(window))
                        {
                            continue;
                        }
                        if (string.Equals(QueryImagePath(candidate.Id), launcherPath, StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }
                    catch (InvalidOperationException)
                    {
                    }
                }
            }
            return false;
        }

        private static string QueryImagePath(int processId)
        {
            IntPtr process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, processId);
            if (process == IntPtr.Zero)
            {
                return null;
            }
            try
            {
                StringBuilder path = new StringBuilder(32768);
                int length = path.Capacity;
                return QueryFullProcessImageName(process, 0, path, ref length) ? path.ToString(0, length) : null;
            }
            finally
            {
                CloseHandle(process);
            }
        }

        private const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000;

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool IsWindowVisible(IntPtr window);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint desiredAccess, bool inheritHandle, int processId);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool QueryFullProcessImageName(IntPtr process, int flags, StringBuilder path, ref int length);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool CloseHandle(IntPtr handle);

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                poll.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
