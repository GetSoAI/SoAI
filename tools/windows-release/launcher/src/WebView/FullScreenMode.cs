// SoAI Windows launcher FullScreenMode [FullScreenMode.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal static class FullScreenMode
    {
        private sealed class Snapshot
        {
            public FormBorderStyle BorderStyle;
            public FormWindowState WindowState;
            public Rectangle Bounds;
            public bool TopMost;
        }

        private static readonly Dictionary<Form, Snapshot> Snapshots = new Dictionary<Form, Snapshot>();

        public static void Set(Form form, bool fullScreen)
        {
            if (form == null || form.IsDisposed)
            {
                return;
            }

            if (fullScreen)
            {
                if (Snapshots.ContainsKey(form))
                {
                    return;
                }
                Snapshots[form] = new Snapshot
                {
                    BorderStyle = form.FormBorderStyle,
                    WindowState = form.WindowState,
                    Bounds = form.Bounds,
                    TopMost = form.TopMost
                };
                Rectangle bounds = Screen.FromControl(form).Bounds;
                form.SuspendLayout();
                form.WindowState = FormWindowState.Normal;
                form.FormBorderStyle = FormBorderStyle.None;
                form.Bounds = bounds;
                form.TopMost = true;
                form.ResumeLayout();
                return;
            }

            Snapshot snapshot;
            if (!Snapshots.TryGetValue(form, out snapshot))
            {
                return;
            }
            Snapshots.Remove(form);
            form.SuspendLayout();
            form.TopMost = snapshot.TopMost;
            form.FormBorderStyle = snapshot.BorderStyle;
            form.Bounds = snapshot.Bounds;
            form.WindowState = snapshot.WindowState;
            form.ResumeLayout();
        }
    }
}
