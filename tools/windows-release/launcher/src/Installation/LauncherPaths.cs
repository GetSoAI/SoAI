// SoAI Windows launcher LauncherPaths [LauncherPaths.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace SoAILauncher
{
    public sealed class LauncherPaths
    {
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint GetLongPathName(string shortPath, StringBuilder longPath, uint bufferLength);

        public static string RemoveWindowsPathNamespace(string path)
        {
            string logical = path.StartsWith("\\\\?\\UNC\\", StringComparison.OrdinalIgnoreCase)
                ? "\\\\" + path.Substring(8)
                : path.StartsWith("\\\\?\\", StringComparison.Ordinal) ? path.Substring(4) : path;
            if (path.StartsWith("\\\\?\\", StringComparison.Ordinal) && !IsAbsoluteFilesystemPath(logical))
            {
                throw new ArgumentException("Extended filesystem paths must be absolute drive or UNC paths.");
            }
            return logical;
        }

        internal static bool IsAbsoluteFilesystemPath(string path)
        {
            string filesystemRoot = Path.GetPathRoot(path);
            return !string.IsNullOrEmpty(filesystemRoot) && (filesystemRoot.StartsWith("\\\\", StringComparison.Ordinal)
                || (filesystemRoot.Length == 3 && filesystemRoot[1] == ':' && (filesystemRoot[2] == '\\' || filesystemRoot[2] == '/')));
        }

        internal static string ToNativeFilesystemPath(string path, bool preservePhysicalName = false)
        {
            string absolute = preservePhysicalName ? path : Path.GetFullPath(path);
            if (preservePhysicalName && !IsAbsoluteFilesystemPath(absolute)) { throw new ArgumentException("Physical filesystem names must be absolute."); }
            if (absolute.StartsWith("\\\\?\\", StringComparison.Ordinal)) { return absolute; }
            return absolute.StartsWith("\\\\", StringComparison.Ordinal)
                ? "\\\\?\\UNC\\" + absolute.Substring(2) : "\\\\?\\" + absolute;
        }

        public string RootDirectory { get; private set; }
        public string BackendDirectory { get; private set; }
        public string BackendMain { get; private set; }
        public string FaviconPath { get; private set; }
        public string AppIconPath { get; private set; }
        public string LogoPath { get; private set; }
        public string LightLogoPath { get; private set; }
        public string DarkBackgroundPath { get; private set; }
        public string LightBackgroundPath { get; private set; }
        public string FrontendDirectory { get; private set; }
        public string LanguageDirectory { get; private set; }
        public string StandalonePythonDirectory { get; private set; }
        public string VenvScriptsDirectory { get; private set; }

        public static string UserStateDirectory
        {
            get
            {
                string localApplicationData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (!IsAbsoluteFilesystemPath(localApplicationData))
                {
                    throw new InvalidOperationException("The Windows local application data folder is unavailable for this account.");
                }
                return Path.Combine(localApplicationData, "SoAI");
            }
        }

        public static string StableRootIdentity(string rootDirectory)
        {
            byte[] input = Encoding.UTF8.GetBytes(Path.GetFullPath(rootDirectory).TrimEnd('\\').ToUpperInvariant());
            using (System.Security.Cryptography.SHA256 algorithm = System.Security.Cryptography.SHA256.Create())
            {
                byte[] digest = algorithm.ComputeHash(input);
                StringBuilder builder = new StringBuilder(32);
                for (int index = 0; index < 16; index++)
                {
                    builder.Append(digest[index].ToString("x2", CultureInfo.InvariantCulture));
                }
                return builder.ToString();
            }
        }

        public static LauncherPaths FromExecutable()
        {
            return FromRoot(AppDomain.CurrentDomain.BaseDirectory);
        }

        public static LauncherPaths FromRoot(string directory)
        {
            string root = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            StringBuilder buffer = new StringBuilder(32768);
            uint length = GetLongPathName(ToNativeFilesystemPath(root), buffer, (uint)buffer.Capacity);
            if (length == 0 || length >= buffer.Capacity)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "The launcher installation directory cannot be resolved to its real filesystem path.");
            }
            root = buffer.ToString();
            root = RemoveWindowsPathNamespace(root);
            LauncherPaths paths = new LauncherPaths();
            paths.RootDirectory = root;
            paths.BackendDirectory = Path.Combine(root, "backend");
            paths.BackendMain = Path.Combine(paths.BackendDirectory, "main.py");
            paths.FaviconPath = Path.Combine(root, "frontend", "favicon.ico");
            paths.AppIconPath = Path.Combine(root, "soai-app.ico");
            paths.FrontendDirectory = Path.Combine(root, "frontend");
            paths.LogoPath = Path.Combine(paths.FrontendDirectory, "assets", "img", "soai", "soai-logo-dark.png");
            paths.LightLogoPath = Path.Combine(paths.FrontendDirectory, "assets", "img", "soai", "soai-logo-light.png");
            paths.DarkBackgroundPath = Path.Combine(paths.FrontendDirectory, "assets", "img", "background-dark.png");
            paths.LightBackgroundPath = Path.Combine(paths.FrontendDirectory, "assets", "img", "background-light.png");
            paths.LanguageDirectory = Path.Combine(paths.FrontendDirectory, "assets", "lang");
            paths.StandalonePythonDirectory = Path.Combine(root, "python");
            paths.VenvScriptsDirectory = Path.Combine(root, "soai_main_venv", "Scripts");
            return paths;
        }

        public static LauncherPaths ForAssetDirectory(string directory)
        {
            LauncherPaths paths = new LauncherPaths();
            paths.RootDirectory = directory;
            paths.FaviconPath = Path.Combine(directory, "soai-app.ico");
            paths.AppIconPath = Path.Combine(directory, "soai-app.ico");
            paths.LogoPath = Path.Combine(directory, "soai-logo-dark.png");
            paths.LightLogoPath = Path.Combine(directory, "soai-logo-light.png");
            paths.DarkBackgroundPath = Path.Combine(directory, "background-dark.png");
            paths.LightBackgroundPath = Path.Combine(directory, "background-light.png");
            paths.LanguageDirectory = Path.Combine(directory, "lang");
            return paths;
        }

        public string ResolveLaunchPythonExecutable()
        {
            ResolveBootstrapPythonExecutable();

            string venvPath = Path.Combine(RootDirectory, "soai_main_venv");
            string venvPython = Path.Combine(RootDirectory, "soai_main_venv", "Scripts", "python.exe");
            if (!Directory.Exists(ToNativeFilesystemPath(venvPath)) || !File.Exists(ToNativeFilesystemPath(venvPython)))
            {
                throw new InvalidOperationException("The SoAI managed Python environment is missing or incomplete. Please reinstall SoAI.");
            }

            if (!IsUsablePythonExecutable(venvPython))
            {
                throw new InvalidOperationException("The SoAI managed Python environment is damaged. Please reinstall SoAI.");
            }
            return venvPython;
        }

        internal NativeImageAllowance ManagedRuntimeReadinessAllowance(TimeSpan ordinary)
        {
            return NativeImageBudget.Calculate(
                ordinary.TotalSeconds,
                new string[] { StandalonePythonDirectory, Path.Combine(RootDirectory, "soai_main_venv") },
                new string[0],
                new string[0],
                0);
        }

        internal string ResolveStopPythonExecutable()
        {
            string python = Path.Combine(VenvScriptsDirectory, "python.exe");
            uint attributes = NativeFilesystemHandles.GetFileAttributes(ToNativeFilesystemPath(python));
            if (attributes == uint.MaxValue || (attributes & 0x410) != 0)
            {
                throw new InvalidOperationException("The installed stop runtime is missing, inaccessible, or not a regular file. Repair SoAI with its installer, then retry stop.");
            }
            return python;
        }

        public string ResolveBootstrapPythonExecutable()
        {
            string bootstrapPython = ResolveStandalonePythonExecutable();
            if (!File.Exists(ToNativeFilesystemPath(bootstrapPython)) || !IsUsablePythonExecutable(bootstrapPython))
            {
                throw new FileNotFoundException("The bundled Python 3.13 runtime is missing or damaged. Please reinstall SoAI.", bootstrapPython);
            }
            return bootstrapPython;
        }

        internal string ResolveStandalonePythonExecutable()
        {
            string[] candidates = new string[]
            {
                Path.Combine(RootDirectory, "python", "python.exe"),
                Path.Combine(RootDirectory, "python-3.13", "python.exe"),
                Path.Combine(RootDirectory, "runtime", "python", "python.exe"),
                Path.Combine(RootDirectory, "runtime", "python-3.13", "python.exe"),
                Path.Combine(RootDirectory, "soai_python", "python.exe")
            };

            foreach (string candidate in candidates)
            {
                if (File.Exists(ToNativeFilesystemPath(candidate)))
                {
                    return candidate;
                }
            }
            return candidates[0];
        }

        private static bool IsUsablePythonExecutable(string python)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = NativeBackendJob.ResolveProcessPath(python, preserveExecutableNamespace: true);
                psi.Arguments = "--version";
                psi.WorkingDirectory = NativeBackendJob.ResolveProcessPath(Path.GetDirectoryName(python) ?? Environment.CurrentDirectory, true);
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                using (Process process = Process.Start(psi))
                {
                    if (process == null)
                    {
                        return false;
                    }
                    if (!process.WaitForExit(5000))
                    {
                        BackendProcess.KillQuietly(process);
                        return false;
                    }
                    string output = (process.StandardOutput.ReadToEnd() + Environment.NewLine + process.StandardError.ReadToEnd()).Trim();
                    return process.ExitCode == 0 && output.IndexOf("Python 3.13", StringComparison.OrdinalIgnoreCase) >= 0;
                }
            }
            catch
            {
                return false;
            }
        }

        public string ResolveWebView2RuntimeDirectory()
        {
            string[] candidates = new string[]
            {
                Path.Combine(RootDirectory, "webview2"),
                Path.Combine(RootDirectory, "WebView2"),
                Path.Combine(RootDirectory, "runtime", "webview2"),
                Path.Combine(RootDirectory, "Microsoft.WebView2.FixedVersionRuntime.149.0.4022.98.x64")
            };

            foreach (string candidate in candidates)
            {
                string resolved = ResolveWebView2ExecutableFolder(candidate);
                if (!string.IsNullOrWhiteSpace(resolved))
                {
                    return resolved;
                }
            }
            return string.Empty;
        }

        private static string ResolveWebView2ExecutableFolder(string candidate)
        {
            try
            {
                if (string.IsNullOrWhiteSpace(candidate) || !Directory.Exists(candidate))
                {
                    return string.Empty;
                }
                if (File.Exists(Path.Combine(candidate, "msedgewebview2.exe")))
                {
                    return candidate;
                }

                foreach (string directory in Directory.GetDirectories(candidate, "Microsoft.WebView2.FixedVersionRuntime.*", SearchOption.TopDirectoryOnly))
                {
                    if (File.Exists(Path.Combine(directory, "msedgewebview2.exe")))
                    {
                        return directory;
                    }
                }

                foreach (string directory in Directory.GetDirectories(candidate, "*", SearchOption.TopDirectoryOnly))
                {
                    if (File.Exists(Path.Combine(directory, "msedgewebview2.exe")))
                    {
                        return directory;
                    }
                }
            }
            catch
            {
            }
            return string.Empty;
        }

        public Icon TryLoadIcon()
        {
            Icon icon = TryLoadIconFile(AppIconPath);
            if (icon == null)
            {
                icon = TryExtractExecutableIcon();
            }
            if (icon == null && !string.Equals(FaviconPath, AppIconPath, StringComparison.OrdinalIgnoreCase))
            {
                icon = TryLoadIconFile(FaviconPath);
            }
            return icon ?? SystemIcons.Application;
        }

        private static Icon TryLoadIconFile(string path)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
            {
                return null;
            }
            try
            {
                return new Icon(path);
            }
            catch (ArgumentException)
            {
                return null;
            }
            catch (IOException)
            {
                return null;
            }
            catch (UnauthorizedAccessException)
            {
                return null;
            }
            catch (ExternalException)
            {
                return null;
            }
        }

        private static Icon TryExtractExecutableIcon()
        {
            try
            {
                string executable = NativeBackendJob.ReadProcessImagePath(NativeBackendJob.GetCurrentProcess());
                return File.Exists(executable) ? Icon.ExtractAssociatedIcon(executable) : null;
            }
            catch (ArgumentException)
            {
                return null;
            }
            catch (IOException)
            {
                return null;
            }
            catch (UnauthorizedAccessException)
            {
                return null;
            }
            catch (ExternalException)
            {
                return null;
            }
        }

        public Image TryLoadLogo(bool light)
        {
            try
            {
                string path = light ? LightLogoPath : LogoPath;
                if (File.Exists(path))
                {
                    return Image.FromFile(path);
                }
            }
            catch
            {
            }
            return null;
        }

        public Image TryLoadBackground(bool light)
        {
            try
            {
                string path = light ? LightBackgroundPath : DarkBackgroundPath;
                if (File.Exists(path))
                {
                    using (Image background = Image.FromFile(path))
                    {
                        return new Bitmap(background);
                    }
                }
            }
            catch
            {
            }
            return null;
        }
    }
}
