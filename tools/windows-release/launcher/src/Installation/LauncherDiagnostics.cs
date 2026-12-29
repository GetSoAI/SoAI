// SoAI Windows launcher LauncherDiagnostics [LauncherDiagnostics.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.IO;
using System.Text;

namespace SoAILauncher
{
    internal static class LauncherDiagnostics
    {
        private const int BackendOutputLimitBytes = 32768;

        private static string StartupFailurePath
        {
            get { return Path.Combine(LauncherPaths.UserStateDirectory, "launcher-startup-error.txt"); }
        }

        public static string ServiceLogPath(LauncherPaths paths)
        {
            return Path.Combine(paths.RootDirectory, "data", "logs", "soai-service.log");
        }

        public static void ClearStartupFailure()
        {
            try
            {
                if (File.Exists(StartupFailurePath))
                {
                    File.Delete(StartupFailurePath);
                }
            }
            catch
            {
            }
        }

        public static string WriteStartupFailure(LauncherPaths paths, Exception exception)
        {
            try
            {
                string path = StartupFailurePath;
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                StringBuilder builder = new StringBuilder();
                builder.AppendLine("SoAI launcher startup failure");
                builder.AppendLine();
                builder.AppendLine("Install root:");
                if (paths == null)
                {
                    builder.AppendLine("Unresolved: the launcher failed before it verified its program file and installation folder.");
                }
                else
                {
                    builder.AppendLine(paths.RootDirectory ?? string.Empty);
                    builder.AppendLine();
                    builder.AppendLine("Backend entrypoint:");
                    builder.AppendLine(paths.BackendMain ?? string.Empty);
                    builder.AppendLine();
                    builder.AppendLine("Python runtime:");
                    builder.AppendLine(paths.StandalonePythonDirectory ?? string.Empty);
                    builder.AppendLine();
                    builder.AppendLine("Managed Python scripts:");
                    builder.AppendLine(paths.VenvScriptsDirectory ?? string.Empty);
                    builder.AppendLine();
                    builder.AppendLine("Service diagnostics:");
                    builder.AppendLine(ServiceLogPath(paths));
                }
                builder.AppendLine();
                builder.AppendLine("Exception:");
                builder.AppendLine(exception == null ? "Unknown startup failure." : exception.ToString());
                if (File.Exists(path))
                {
                    builder.Insert(0, Environment.NewLine);
                }
                File.AppendAllText(path, builder.ToString(), Encoding.UTF8);
                return path;
            }
            catch
            {
                return string.Empty;
            }
        }

        internal static string ReadLogTail(string path)
        {
            if (!File.Exists(path))
            {
                return "The backend output log was not created.";
            }
            using (FileStream stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            {
                long offset = Math.Max(0, stream.Length - BackendOutputLimitBytes);
                stream.Seek(offset, SeekOrigin.Begin);
                byte[] buffer = new byte[(int)(stream.Length - offset)];
                int totalRead = 0;
                while (totalRead < buffer.Length)
                {
                    int bytesRead = stream.Read(buffer, totalRead, buffer.Length - totalRead);
                    if (bytesRead == 0)
                    {
                        break;
                    }
                    totalRead += bytesRead;
                }
                return Encoding.UTF8.GetString(buffer, 0, totalRead).Trim();
            }
        }
    }
}
