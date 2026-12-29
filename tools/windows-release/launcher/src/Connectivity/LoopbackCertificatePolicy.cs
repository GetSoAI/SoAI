// SoAI Windows launcher LoopbackCertificatePolicy [LoopbackCertificatePolicy.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Net;
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;

namespace SoAILauncher
{
    internal static class LoopbackCertificatePolicy
    {
        private static bool installed;
        private static RemoteCertificateValidationCallback previousCallback;

        public static void Install()
        {
            if (installed)
            {
                return;
            }

            previousCallback = ServicePointManager.ServerCertificateValidationCallback;
            ServicePointManager.ServerCertificateValidationCallback = ValidateServerCertificate;
            installed = true;
        }

        public static bool IsLoopbackUri(string value)
        {
            Uri uri;
            return Uri.TryCreate(value, UriKind.Absolute, out uri) && IsLoopbackHost(uri.Host);
        }

        public static bool AcceptsCertificate(Uri requestUri, SslPolicyErrors sslPolicyErrors)
        {
            if (sslPolicyErrors == SslPolicyErrors.None)
            {
                return true;
            }

            return requestUri != null && IsLoopbackHost(requestUri.Host);
        }

        private static bool ValidateServerCertificate(object sender, X509Certificate certificate, X509Chain chain, SslPolicyErrors sslPolicyErrors)
        {
            HttpWebRequest request = sender as HttpWebRequest;
            if (AcceptsCertificate(request == null ? null : request.Address, sslPolicyErrors))
            {
                return true;
            }

            return previousCallback != null && previousCallback(sender, certificate, chain, sslPolicyErrors);
        }

        private static bool IsLoopbackHost(string host)
        {
            if (string.IsNullOrWhiteSpace(host))
            {
                return false;
            }

            IPAddress address;
            return string.Equals(host, "localhost", StringComparison.OrdinalIgnoreCase)
                || string.Equals(host, "127.0.0.1", StringComparison.OrdinalIgnoreCase)
                || IPAddress.TryParse(host, out address) && IPAddress.IPv6Loopback.Equals(address);
        }
    }
}
