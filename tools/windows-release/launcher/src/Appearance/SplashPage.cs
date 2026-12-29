// SoAI Windows launcher SplashPage [SplashPage.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace SoAILauncher
{
    internal static class SplashPage
    {
        public const string Origin = "https://soai-launcher.invalid";
        public const string PageUri = Origin + "/splash.html";
        private const string ScriptEntry = "launcherSplash";
        private const string PreloaderStart = "<div id=\"page-preloader\"";
        private static readonly Regex Stylesheet = new Regex("<link rel=\"stylesheet\" href=\"\\./assets/[^\"<>]+\" />");
        private static readonly Regex DivisionTag = new Regex("<(/?)div\\b");

        private const string Template = @"<!doctype html>
<html lang=""en"" data-soai-boot-state=""booting"" data-animation-speed=""normal"" data-interface-scale=""100"" class=""theme-dark"" style=""color-scheme: dark"">
    <head>
        <meta charset=""UTF-8"" />
        <meta name=""viewport"" content=""width=device-width, initial-scale=1.0"" />
        <title>SoAI</title>
        @STYLESHEETS@
        <script type=""module"" src=""./assets/build/@SCRIPT@""></script>
    </head>
    <body class=""ui-ready ui-animated"">
        @PRELOADER@
    </body>
</html>
";

        public static string Build(string frontendDirectory)
        {
            try
            {
                if (string.IsNullOrWhiteSpace(frontendDirectory))
                {
                    return null;
                }
                string index = File.ReadAllText(Path.Combine(frontendDirectory, "index.html"), Encoding.UTF8);
                string preloader = ExtractPreloader(index);
                string script = FindScript(Path.Combine(frontendDirectory, "assets", "build", "manifest.json"));
                StringBuilder stylesheets = new StringBuilder();
                foreach (Match stylesheet in Stylesheet.Matches(index.Substring(0, Math.Max(0, index.IndexOf("</head>", StringComparison.Ordinal)))))
                {
                    stylesheets.Append(stylesheet.Value);
                }
                if (preloader == null || script == null || stylesheets.Length == 0)
                {
                    return null;
                }
                return Template
                    .Replace("@STYLESHEETS@", stylesheets.ToString())
                    .Replace("@SCRIPT@", script)
                    .Replace("@PRELOADER@", preloader);
            }
            catch (Exception)
            {
                return null;
            }
        }

        private static string ExtractPreloader(string index)
        {
            int start = index.IndexOf(PreloaderStart, StringComparison.Ordinal);
            if (start < 0)
            {
                return null;
            }
            int depth = 0;
            for (Match tag = DivisionTag.Match(index, start); tag.Success; tag = tag.NextMatch())
            {
                depth += tag.Groups[1].Length == 0 ? 1 : -1;
                if (depth == 0)
                {
                    int end = index.IndexOf('>', tag.Index);
                    return end < 0 ? null : index.Substring(start, end + 1 - start);
                }
            }
            return null;
        }

        private static string FindScript(string manifestPath)
        {
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            serializer.MaxJsonLength = int.MaxValue;
            Dictionary<string, object> manifest = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(manifestPath, Encoding.UTF8));
            foreach (object record in manifest.Values)
            {
                Dictionary<string, object> entry = record as Dictionary<string, object>;
                object name;
                object isEntry;
                object file;
                if (entry != null
                    && entry.TryGetValue("name", out name) && string.Equals(name as string, ScriptEntry, StringComparison.Ordinal)
                    && entry.TryGetValue("isEntry", out isEntry) && true.Equals(isEntry)
                    && entry.TryGetValue("file", out file) && file is string
                    && Regex.IsMatch((string)file, "^js/[A-Za-z0-9_-]+\\.js$"))
                {
                    return (string)file;
                }
            }
            return null;
        }

        public static CoreWebView2WebResourceResponse Respond(
            CoreWebView2Environment environment,
            string frontendDirectory,
            string page,
            CoreWebView2WebResourceRequest request)
        {
            Uri uri;
            if (!string.Equals(request.Method, "GET", StringComparison.OrdinalIgnoreCase)
                || !Uri.TryCreate(request.Uri, UriKind.Absolute, out uri)
                || !string.Equals(uri.GetLeftPart(UriPartial.Authority), Origin, StringComparison.OrdinalIgnoreCase))
            {
                return NotFound(environment);
            }

            string path = Uri.UnescapeDataString(uri.AbsolutePath);
            if (string.Equals(path, "/splash.html", StringComparison.Ordinal))
            {
                return Create(environment, Encoding.UTF8.GetBytes(page), "text/html; charset=utf-8");
            }

            string contentType = ResolveContentType(path);
            if (contentType == null || !path.StartsWith("/assets/", StringComparison.Ordinal))
            {
                return NotFound(environment);
            }
            try
            {
                string root = Path.GetFullPath(frontendDirectory).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                string file = Path.GetFullPath(Path.Combine(root, path.Substring(1).Replace('/', Path.DirectorySeparatorChar)));
                if (!file.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !File.Exists(file))
                {
                    return NotFound(environment);
                }
                return Create(environment, File.ReadAllBytes(file), contentType);
            }
            catch (Exception)
            {
                return NotFound(environment);
            }
        }

        private static string ResolveContentType(string path)
        {
            string extension = Path.GetExtension(path).ToLowerInvariant();
            switch (extension)
            {
                case ".css":
                    return "text/css; charset=utf-8";
                case ".js":
                    return "text/javascript; charset=utf-8";
                case ".png":
                    return "image/png";
                case ".svg":
                    return "image/svg+xml";
                case ".webp":
                    return "image/webp";
                case ".jpg":
                case ".jpeg":
                    return "image/jpeg";
                case ".woff2":
                    return "font/woff2";
                default:
                    return null;
            }
        }

        private static CoreWebView2WebResourceResponse Create(CoreWebView2Environment environment, byte[] content, string contentType)
        {
            return environment.CreateWebResourceResponse(
                new MemoryStream(content),
                200,
                "OK",
                "Content-Type: " + contentType + "\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff");
        }

        private static CoreWebView2WebResourceResponse NotFound(CoreWebView2Environment environment)
        {
            return environment.CreateWebResourceResponse(null, 404, "Not Found", "Cache-Control: no-store");
        }
    }
}
