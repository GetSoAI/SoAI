// SoAI Windows launcher TrustedWebContent [TrustedWebContent.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Diagnostics;

namespace SoAILauncher
{
    internal static class TrustedWebContent
    {
        public static bool IsBlankWindowUri(string value)
        {
            string text = (value ?? string.Empty).Trim();
            return text.Length == 0 || string.Equals(text, "about:blank", StringComparison.OrdinalIgnoreCase);
        }

        public static bool IsTrustedAppUri(string value)
        {
            Uri uri;
            if (!Uri.TryCreate(value, UriKind.Absolute, out uri))
            {
                return false;
            }

            return (string.Equals(uri.Scheme, "http", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(uri.Scheme, "https", StringComparison.OrdinalIgnoreCase))
                && LoopbackCertificatePolicy.IsLoopbackUri(uri.AbsoluteUri);
        }

        public static bool IsWebViewGeneratedContentUri(string value)
        {
            Uri uri;
            if (!Uri.TryCreate(value, UriKind.Absolute, out uri))
            {
                return false;
            }

            return string.Equals(uri.Scheme, "blob", StringComparison.OrdinalIgnoreCase)
                || string.Equals(uri.Scheme, "data", StringComparison.OrdinalIgnoreCase);
        }

        public static bool TryOpenExternalUri(string value, bool userInitiated)
        {
            if (!userInitiated)
            {
                return false;
            }

            Uri uri;
            if (!Uri.TryCreate(value, UriKind.Absolute, out uri))
            {
                return false;
            }
            if (!string.Equals(uri.Scheme, "http", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(uri.Scheme, "https", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(uri.Scheme, "mailto", StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            try
            {
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = uri.AbsoluteUri;
                psi.UseShellExecute = true;
                Process.Start(psi);
                return true;
            }
            catch
            {
                return false;
            }
        }
    }
}
