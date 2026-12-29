// SoAI Windows launcher DesktopLauncherInstance [DesktopLauncherInstance.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class DesktopLauncherInstance : IDisposable
    {
        private readonly Mutex ownership;
        private readonly EventWaitHandle activation;
        private readonly EventWaitHandle closing;
        private readonly EventWaitHandle stopRequested;
        private bool ownsDesktop;
        private System.Windows.Forms.Timer activationTimer;

        public DesktopLauncherInstance(string rootDirectory)
        {
            string account;
            using (WindowsIdentity identity = WindowsIdentity.GetCurrent()) { account = identity.User.Value; }
            string name = "Local\\SoAI.Desktop." + account + "." + LauncherPaths.StableRootIdentity(rootDirectory);
            try
            {
                ownership = new Mutex(false, name + ".Owner");
                activation = new EventWaitHandle(false, EventResetMode.AutoReset, name + ".Activate");
                closing = new EventWaitHandle(false, EventResetMode.ManualReset, name + ".Closing");
                EventWaitHandleSecurity security = new EventWaitHandleSecurity();
                security.SetAccessRuleProtection(true, false);
                foreach (SecurityIdentifier identity in new SecurityIdentifier[] {
                    new SecurityIdentifier(account),
                    new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                    new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null) })
                {
                    security.AddAccessRule(new EventWaitHandleAccessRule(identity, EventWaitHandleRights.FullControl, AccessControlType.Allow));
                }
                bool created;
                using (Process current = Process.GetCurrentProcess())
                {
                    stopRequested = new EventWaitHandle(false, EventResetMode.AutoReset, StopEventName(rootDirectory, current), out created, security);
                }
                if (!created) { throw new InvalidOperationException("The desktop stop channel is already owned; startup cannot verify its identity."); }
            }
            catch
            {
                Dispose();
                throw;
            }
        }

        public bool AcquireOrActivate()
        {
            Stopwatch deadline = Stopwatch.StartNew();
            while (true)
            {
                try { ownsDesktop = ownership.WaitOne(0); }
                catch (AbandonedMutexException) { ownsDesktop = true; }
                if (ownsDesktop)
                {
                    closing.Reset();
                    return true;
                }
                if (!closing.WaitOne(0))
                {
                    activation.Set();
                    if (!closing.WaitOne(0)) { return false; }
                }
                if (deadline.Elapsed >= TimeSpan.FromSeconds(10))
                {
                    throw new TimeoutException("The existing desktop launcher did not finish closing within ten seconds.");
                }
                Thread.Sleep(50);
            }
        }

        public void BeginShutdown()
        {
            closing.Set();
        }

        private static string StopEventName(string rootDirectory, Process process)
        {
            return "Global\\SoAI.Desktop.Stop." + LauncherPaths.StableRootIdentity(rootDirectory)
                + "." + process.Id.ToString(CultureInfo.InvariantCulture)
                + "." + process.StartTime.ToUniversalTime().ToFileTimeUtc().ToString("x16", CultureInfo.InvariantCulture);
        }

        internal static bool TryRequestStop(string rootDirectory, Process process)
        {
            try
            {
                using (EventWaitHandle request = EventWaitHandle.OpenExisting(StopEventName(rootDirectory, process), EventWaitHandleRights.Modify))
                {
                    request.Set();
                    return true;
                }
            }
            catch (WaitHandleCannotBeOpenedException)
            {
                return false;
            }
        }

        public void Attach(Form form, Func<bool> canActivate, Action restoreMainWindow, Action requestStop)
        {
            if (!ownsDesktop) { throw new InvalidOperationException("Desktop ownership is required before attaching a window."); }
            activationTimer = new System.Windows.Forms.Timer();
            activationTimer.Interval = 200;
            activationTimer.Tick += delegate
            {
                if (stopRequested.WaitOne(0)) { requestStop(); return; }
                if (!canActivate() || !activation.WaitOne(0)) { return; }
                restoreMainWindow();
                if (form.WindowState == FormWindowState.Minimized) { form.WindowState = FormWindowState.Normal; }
                form.Activate();
                if (!SetForegroundWindow(form.Handle)) { FlashWindow(form.Handle, true); }
            };
            activationTimer.Start();
        }

        public void Dispose()
        {
            if (activationTimer != null) { activationTimer.Dispose(); }
            if (ownsDesktop)
            {
                closing.Set();
                ownership.ReleaseMutex();
                ownsDesktop = false;
            }
            if (stopRequested != null) { stopRequested.Dispose(); }
            if (closing != null) { closing.Dispose(); }
            if (activation != null) { activation.Dispose(); }
            if (ownership != null) { ownership.Dispose(); }
        }

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetForegroundWindow(IntPtr window);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool FlashWindow(IntPtr window, bool invert);
    }
}
