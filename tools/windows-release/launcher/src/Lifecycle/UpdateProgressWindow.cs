// SoAI Windows launcher UpdateProgressWindow [UpdateProgressWindow.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal static class UpdateProgressWindow
    {
        private const string HostDirectoryName = "update-progress";
        private const string Argument = "--soai-update-progress";
        private static readonly string[] HostFiles = new string[]
        {
            "soai.exe",
            "soai.exe.config",
            "Microsoft.Web.WebView2.Core.dll",
            "Microsoft.Web.WebView2.WinForms.dll",
            "soai-app.ico"
        };
        private static readonly string[] HostLogos = new string[] { "soai-logo-dark.png", "soai-logo-light.png" };

        public static bool IsCommand(string[] args)
        {
            return args != null && args.Length == 3 && string.Equals(args[0], Argument, StringComparison.Ordinal);
        }

        public static int Run(string[] args)
        {
            string installRoot = Path.GetFullPath(args[1]);
            if (!File.Exists(Path.Combine(installRoot, "soai.exe")) || !ReleaseVersionText.IsValid(args[2]))
            {
                return 2;
            }
            LoopbackCertificatePolicy.Install();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (UpdateProgressForm form = new UpdateProgressForm(installRoot, args[2]))
            {
                Application.Run(form);
            }
            return 0;
        }

        public static bool TryStart(LauncherPaths paths, string targetVersion)
        {
            try
            {
                string hostRoot = Path.Combine(LauncherPaths.UserStateDirectory, HostDirectoryName);
                RemoveIdleHosts(hostRoot);
                string host = Path.Combine(hostRoot, Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(host);
                foreach (string name in HostFiles)
                {
                    File.Copy(Path.Combine(paths.RootDirectory, name), Path.Combine(host, name), false);
                }
                foreach (string name in HostLogos)
                {
                    File.Copy(Path.Combine(paths.FrontendDirectory, "assets", "img", "soai", name), Path.Combine(host, name), false);
                }
                File.Copy(paths.DarkBackgroundPath, Path.Combine(host, "background-dark.png"), false);
                File.Copy(paths.LightBackgroundPath, Path.Combine(host, "background-light.png"), false);
                CopyLanguages(paths, Path.Combine(host, "lang"));
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = Path.Combine(host, "soai.exe");
                startInfo.Arguments = BackendProcess.BuildArgumentString(new string[] { Argument, paths.RootDirectory, targetVersion }).TrimStart();
                startInfo.WorkingDirectory = host;
                startInfo.UseShellExecute = false;
                using (Process.Start(startInfo))
                {
                }
                return true;
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
                return false;
            }
        }

        private static void CopyLanguages(LauncherPaths paths, string hostLanguages)
        {
            Directory.CreateDirectory(hostLanguages);
            string language = LauncherAppearance.Load(LauncherPaths.UserStateDirectory).Language;
            foreach (string code in new string[] { SplashCatalog.DefaultLanguage, language })
            {
                string source = Path.Combine(paths.LanguageDirectory, code + ".json");
                string target = Path.Combine(hostLanguages, code + ".json");
                if (File.Exists(source) && !File.Exists(target))
                {
                    File.Copy(source, target, false);
                }
            }
        }

        private static void RemoveIdleHosts(string hostRoot)
        {
            if (!Directory.Exists(hostRoot))
            {
                return;
            }
            foreach (string host in Directory.GetDirectories(hostRoot))
            {
                try
                {
                    Directory.Delete(host, true);
                }
                catch (IOException)
                {
                }
                catch (UnauthorizedAccessException)
                {
                }
            }
        }
    }
}
