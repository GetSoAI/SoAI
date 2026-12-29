// SoAI Windows launcher BackendProcess [BackendProcess.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace SoAILauncher
{
    internal static class BackendProcess
    {
        private const int InstallCommandTimeoutMilliseconds = 18000000;

        public static Process StartForeground(LauncherPaths paths, string[] args)
        {
            ProcessStartInfo psi = CreateProcessStartInfo(paths, args);
            psi.CreateNoWindow = true;
            psi.UseShellExecute = false;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            return Process.Start(psi);
        }

        public static void KillQuietly(Process process)
        {
            if (process == null)
            {
                return;
            }
            try
            {
                if (!process.HasExited)
                {
                    process.Kill();
                }
            }
            catch
            {
            }
        }

        public static int RunForeground(LauncherPaths paths, string[] args)
        {
            if (LauncherCommand.IsInstallCommand(args) || LauncherCommand.IsPasswordResetCommand(args))
            {
                string python = NativeBackendJob.ResolveProcessPath(ResolvePython(paths, args), preserveExecutableNamespace: true);
                RequireBackendMain(paths);
                ConfigureBackendEnvironment(paths);
                using (NativeBackendJob job = NativeBackendJob.StartConsoleProcess(
                    python, "-B " + Quote(paths.BackendMain) + BuildArgumentString(args), paths.RootDirectory))
                {
                    if (LauncherCommand.IsPasswordResetCommand(args)) { job.ProcessHandle.WaitForExit(); }
                    else if (!job.ProcessHandle.WaitForExit(InstallCommandTimeoutMilliseconds))
                    {
                        throw new TimeoutException("Installation exceeded its bounded deadline. Preserve the installation diagnostics before retrying.");
                    }
                    return job.ExitCode;
                }
            }
            Process process = StartForeground(paths, args);
            process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null)
                {
                    Console.Out.WriteLine(e.Data);
                }
            };
            process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null)
                {
                    Console.Error.WriteLine(e.Data);
                }
            };
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            process.WaitForExit();
            return process.ExitCode;
        }

        private static ProcessStartInfo CreateProcessStartInfo(LauncherPaths paths, string[] args)
        {
            string python = ResolvePython(paths, args);
            if (!File.Exists(LauncherPaths.ToNativeFilesystemPath(python)))
            {
                throw new FileNotFoundException("The bundled Python 3.13 runtime is missing or damaged. Please reinstall SoAI.", python);
            }
            RequireBackendMain(paths);

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = NativeBackendJob.ResolveProcessPath(python, preserveExecutableNamespace: true);
            psi.Arguments = (LauncherCommand.IsStatusOnlyCommand(args)
                ? "-P -m app.cli.entrypoint" : Quote(paths.BackendMain)) + BuildArgumentString(args);
            psi.WorkingDirectory = NativeBackendJob.ResolveProcessPath(paths.RootDirectory, true);
            ApplyBackendEnvironment(paths, psi.EnvironmentVariables);
            return psi;
        }

        internal static string ResolvePython(LauncherPaths paths, string[] args)
        {
            return LauncherCommand.IsInstallCommand(args)
                ? paths.ResolveBootstrapPythonExecutable()
                : paths.ResolveLaunchPythonExecutable();
        }

        internal static void RequireBackendMain(LauncherPaths paths)
        {
            if (!File.Exists(LauncherPaths.ToNativeFilesystemPath(paths.BackendMain)))
            {
                throw new FileNotFoundException("SoAI backend entrypoint was not found.", paths.BackendMain);
            }
        }

        internal static void ConfigureBackendEnvironment(LauncherPaths paths)
        {
            ClearInheritedPythonEnvironment();
            Environment.SetEnvironmentVariable("PATH", BuildProcessPath(paths, Environment.GetEnvironmentVariable("PATH")));
            Environment.SetEnvironmentVariable("SOAI_GUI_LAUNCHED", "1");
            Environment.SetEnvironmentVariable("SOAI_NO_BROWSER", "1");
            Environment.SetEnvironmentVariable("PYTHONPATH", paths.BackendDirectory);
            Environment.SetEnvironmentVariable("PYTHONNOUSERSITE", "1");
            Environment.SetEnvironmentVariable("PYTHONUTF8", "1");
            Environment.SetEnvironmentVariable("PYTHONIOENCODING", "utf-8");
        }

        private static void ApplyBackendEnvironment(LauncherPaths paths, System.Collections.Specialized.StringDictionary environment)
        {
            ClearInheritedPythonEnvironment(environment);
            environment["PATH"] = BuildProcessPath(paths, environment["PATH"]);
            environment["SOAI_GUI_LAUNCHED"] = "1";
            environment["SOAI_NO_BROWSER"] = "1";
            environment["PYTHONPATH"] = paths.BackendDirectory;
            environment["PYTHONNOUSERSITE"] = "1";
            environment["PYTHONUTF8"] = "1";
            environment["PYTHONIOENCODING"] = "utf-8";
        }

        private static void ClearInheritedPythonEnvironment()
        {
            List<string> names = new List<string>();
            foreach (string name in Environment.GetEnvironmentVariables().Keys)
            {
                if (name.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase))
                {
                    names.Add(name);
                }
            }
            foreach (string name in names)
            {
                Environment.SetEnvironmentVariable(name, null);
            }
        }

        private static void ClearInheritedPythonEnvironment(System.Collections.Specialized.StringDictionary environment)
        {
            List<string> names = new List<string>();
            foreach (string name in environment.Keys)
            {
                if (name.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase))
                {
                    names.Add(name);
                }
            }
            foreach (string name in names)
            {
                environment.Remove(name);
            }
        }

        internal static string BuildProcessPath(LauncherPaths paths, string inheritedPath)
        {
            List<string> parts = new List<string>();
            AddExistingDirectory(parts, paths.RootDirectory);
            AddExistingDirectory(parts, paths.StandalonePythonDirectory);
            AddExistingDirectory(parts, paths.VenvScriptsDirectory);
            if (!string.IsNullOrWhiteSpace(inheritedPath))
            {
                parts.Add(inheritedPath);
            }
            return string.Join(Path.PathSeparator.ToString(), parts.ToArray());
        }

        private static void AddExistingDirectory(List<string> parts, string path)
        {
            if (!string.IsNullOrWhiteSpace(path) && Directory.Exists(LauncherPaths.ToNativeFilesystemPath(path)))
            {
                parts.Add(path);
            }
        }

        internal static string BuildArgumentString(string[] args)
        {
            if (args == null || args.Length == 0)
            {
                return string.Empty;
            }
            StringBuilder builder = new StringBuilder();
            foreach (string arg in args)
            {
                builder.Append(' ');
                builder.Append(Quote(arg ?? string.Empty));
            }
            return builder.ToString();
        }

        internal static string Quote(string value)
        {
            if (value == null)
            {
                value = string.Empty;
            }
            StringBuilder builder = new StringBuilder();
            builder.Append('"');
            int backslashes = 0;
            foreach (char character in value)
            {
                if (character == '\\')
                {
                    backslashes += 1;
                    continue;
                }
                if (character == '"')
                {
                    builder.Append('\\', backslashes * 2 + 1);
                    builder.Append('"');
                    backslashes = 0;
                    continue;
                }
                if (backslashes > 0)
                {
                    builder.Append('\\', backslashes);
                    backslashes = 0;
                }
                builder.Append(character);
            }
            if (backslashes > 0)
            {
                builder.Append('\\', backslashes * 2);
            }
            builder.Append('"');
            return builder.ToString();
        }
    }
}
