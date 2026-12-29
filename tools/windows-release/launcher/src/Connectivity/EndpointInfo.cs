// SoAI Windows launcher EndpointInfo [EndpointInfo.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Globalization;

namespace SoAILauncher
{
    internal sealed class EndpointInfo
    {
        public EndpointInfo(string scheme, string host, int port)
        {
            Scheme = (scheme ?? "http").Trim().ToLowerInvariant();
            Host = string.IsNullOrWhiteSpace(host) ? "127.0.0.1" : host.Trim();
            Port = port;
        }

        public string Scheme { get; private set; }
        public string Host { get; private set; }
        public int Port { get; private set; }

        public string BaseUrl
        {
            get
            {
                return Scheme + "://" + Host + ":" + Port.ToString(CultureInfo.InvariantCulture) + "/";
            }
        }

        public string HealthUrl
        {
            get
            {
                return BaseUrl + "api/v1/system/health";
            }
        }

        public string AuthenticationCookieName
        {
            get { return Scheme == "https" ? "__Host-soai-token" : "soai-http-token"; }
        }

        public bool IsSameOrigin(string value)
        {
            Uri uri;
            if (!Uri.TryCreate(value, UriKind.Absolute, out uri) || !LoopbackCertificatePolicy.IsLoopbackUri(uri.AbsoluteUri))
            {
                return false;
            }

            return string.Equals(uri.Scheme, Scheme, StringComparison.OrdinalIgnoreCase)
                && uri.Port == Port;
        }

        public string RebaseAppUri(string value, EndpointInfo previous)
        {
            if (previous == null || !previous.IsSameOrigin(value)) return null;
            Uri source = new Uri(value, UriKind.Absolute);
            string original = source.OriginalString.Trim();
            string authorityPrefix = source.Scheme + "://";
            if (!original.StartsWith(authorityPrefix, StringComparison.OrdinalIgnoreCase)) return null;
            int routeStart = original.IndexOfAny(new char[] { '/', '?', '#' }, authorityPrefix.Length);
            if (routeStart < 0) return BaseUrl;
            string route = original.Substring(routeStart);
            return BaseUrl.TrimEnd('/') + (route[0] == '/' ? route : "/" + route);
        }

        public bool IsTransportChangeUri(string value)
        {
            Uri destination;
            return Uri.TryCreate(value, UriKind.Absolute, out destination)
                && LoopbackCertificatePolicy.IsLoopbackUri(value)
                && destination.UserInfo.Length == 0
                && destination.Port == Port
                && (destination.Scheme == "http" || destination.Scheme == "https")
                && destination.Scheme != Scheme;
        }
    }
}
