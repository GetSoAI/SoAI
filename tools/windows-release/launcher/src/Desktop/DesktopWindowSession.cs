// SoAI Windows launcher DesktopWindowSession [DesktopWindowSession.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class DesktopWindowSession : ApplicationContext
    {
        private readonly Form mainWindow;
        private readonly Action beginShutdown;
        private readonly List<Form> detachedWindows = new List<Form>();

        public DesktopWindowSession(Form mainWindow, Action beginShutdown)
        {
            this.mainWindow = mainWindow;
            this.beginShutdown = beginShutdown;
            mainWindow.FormClosed += delegate { ExitThread(); };
        }

        public bool MainDismissed { get; private set; }
        public bool IsClosing { get; private set; }
        public Form[] DetachedWindows { get { return detachedWindows.ToArray(); } }

        public Form[] ReleaseDetachedWindows()
        {
            if (!IsClosing) { throw new InvalidOperationException("Detached windows can only be released during desktop shutdown."); }
            Form[] windows = detachedWindows.ToArray();
            detachedWindows.Clear();
            return windows;
        }

        public void RegisterDetachedWindow(Form window)
        {
            if (IsClosing) { throw new InvalidOperationException("The desktop session is closing."); }
            detachedWindows.Add(window);
            window.FormClosed += delegate
            {
                detachedWindows.Remove(window);
                CloseIfLastWindow();
            };
        }

        public bool TryDismissMainWindow(CloseReason reason)
        {
            if (IsClosing || reason != CloseReason.UserClosing || !HasDetachedPages()) { return false; }
            MainDismissed = true;
            mainWindow.Hide();
            return true;
        }

        public void RestoreMainWindow()
        {
            if (IsClosing) { return; }
            MainDismissed = false;
            mainWindow.Show();
        }

        public void BeginShutdown()
        {
            if (IsClosing) { return; }
            IsClosing = true;
            beginShutdown();
        }

        private bool HasDetachedPages()
        {
            return detachedWindows.Any(window => !window.IsDisposed && window.Visible && window.ShowInTaskbar);
        }

        private void CloseIfLastWindow()
        {
            if (!MainDismissed || IsClosing || HasDetachedPages()) { return; }
            BeginShutdown();
            mainWindow.Close();
        }
    }
}
