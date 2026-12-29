// SoAI Windows launcher DownloadTargets [DownloadTargets.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using System;
using System.Globalization;
using System.IO;

namespace SoAILauncher
{
    internal static class DownloadTargets
    {
        public static string ResolveDownloadDirectory()
        {
            string userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (string.IsNullOrWhiteSpace(userProfile))
            {
                userProfile = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
            }
            if (string.IsNullOrWhiteSpace(userProfile))
            {
                userProfile = Path.GetTempPath();
            }
            return Path.Combine(userProfile, "Downloads");
        }

        public static string ResolveFileName(CoreWebView2DownloadStartingEventArgs e)
        {
            string fileName = FileNameFromPath(e.ResultFilePath);
            if (string.IsNullOrWhiteSpace(fileName))
            {
                fileName = FileNameFromContentDisposition(e.DownloadOperation == null ? string.Empty : e.DownloadOperation.ContentDisposition);
            }
            if (string.IsNullOrWhiteSpace(fileName))
            {
                fileName = FileNameFromUri(e.DownloadOperation == null ? string.Empty : e.DownloadOperation.Uri);
            }
            if (string.IsNullOrWhiteSpace(fileName))
            {
                fileName = "soai-download-" + DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture);
            }
            return SanitizeFileName(fileName);
        }

        public static string ResolveUniquePath(string directory, string fileName)
        {
            string safeName = SanitizeFileName(fileName);
            string candidate = Path.Combine(directory, safeName);
            if (!File.Exists(candidate))
            {
                return candidate;
            }

            string name = Path.GetFileNameWithoutExtension(safeName);
            string extension = Path.GetExtension(safeName);
            for (int i = 1; i < 10000; i++)
            {
                candidate = Path.Combine(directory, name + " (" + i.ToString(CultureInfo.InvariantCulture) + ")" + extension);
                if (!File.Exists(candidate))
                {
                    return candidate;
                }
            }
            return Path.Combine(directory, name + "-" + Guid.NewGuid().ToString("N") + extension);
        }

        private static string FileNameFromPath(string path)
        {
            try
            {
                return Path.GetFileName(path ?? string.Empty);
            }
            catch
            {
                return string.Empty;
            }
        }

        private static string FileNameFromUri(string value)
        {
            Uri uri;
            if (!Uri.TryCreate(value, UriKind.Absolute, out uri))
            {
                return string.Empty;
            }
            return FileNameFromPath(Uri.UnescapeDataString(uri.LocalPath));
        }

        private static string FileNameFromContentDisposition(string value)
        {
            string text = value ?? string.Empty;
            string extended = ExtractContentDispositionValue(text, "filename*=");
            if (!string.IsNullOrWhiteSpace(extended))
            {
                int charsetSeparator = extended.IndexOf("''", StringComparison.Ordinal);
                if (charsetSeparator >= 0)
                {
                    extended = extended.Substring(charsetSeparator + 2);
                }
                return FileNameFromPath(Uri.UnescapeDataString(extended));
            }

            string fileName = ExtractContentDispositionValue(text, "filename=");
            return FileNameFromPath(fileName);
        }

        private static string ExtractContentDispositionValue(string text, string key)
        {
            int index = text.IndexOf(key, StringComparison.OrdinalIgnoreCase);
            if (index < 0)
            {
                return string.Empty;
            }
            string value = text.Substring(index + key.Length).Trim();
            int semicolon = value.IndexOf(';');
            if (semicolon >= 0)
            {
                value = value.Substring(0, semicolon).Trim();
            }
            if (value.Length >= 2 && value[0] == '"' && value[value.Length - 1] == '"')
            {
                value = value.Substring(1, value.Length - 2);
            }
            return value;
        }

        private static string SanitizeFileName(string value)
        {
            string name = FileNameFromPath(value);
            if (string.IsNullOrWhiteSpace(name))
            {
                name = "soai-download";
            }
            foreach (char invalid in Path.GetInvalidFileNameChars())
            {
                name = name.Replace(invalid, '_');
            }
            name = name.Trim().TrimEnd('.');
            return string.IsNullOrWhiteSpace(name) ? "soai-download" : name;
        }
    }
}
