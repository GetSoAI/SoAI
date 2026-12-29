// SoAI Windows launcher DesktopLauncherBridge [DesktopLauncherBridge.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using System;
using System.Collections.Generic;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal static class DesktopLauncherBridge
    {
        private const string Channel = "soai.desktopLauncher.v1";
        internal const string CapabilityScript = "(function(){'use strict';var capability=Object.freeze({platform:'windows',protocolVersion:1});" +
            "try{Object.defineProperty(window,'soaiDesktopLauncher',{value:capability,writable:false,configurable:false});}" +
            "catch(e){window.soaiDesktopLauncher=capability;}})();";

        public static async Task AttachAsync(
            CoreWebView2 core,
            Func<string, bool> isTrustedSource,
            Action<string> onUpdateHandoff,
            Action onBootReveal,
            Action<LauncherAppearance, bool> onAppearance)
        {
            await core.AddScriptToExecuteOnDocumentCreatedAsync(CapabilityScript);
            core.WebMessageReceived += delegate(object sender, CoreWebView2WebMessageReceivedEventArgs e)
            {
                Dictionary<string, object> message;
                string command;
                if (!HostWebMessages.TryRead(e, isTrustedSource, Channel, out message, out command))
                {
                    return;
                }
                if (string.Equals(command, "updateHandoff", StringComparison.Ordinal))
                {
                    object versionValue;
                    string version = message.TryGetValue("targetVersion", out versionValue) ? versionValue as string : null;
                    if (message.Count != 3 || !ReleaseVersionText.IsValid(version))
                    {
                        return;
                    }
                    onUpdateHandoff(version);
                }
                else if (string.Equals(command, "bootReveal", StringComparison.Ordinal) && message.Count == 2)
                {
                    onBootReveal();
                }
                else if (string.Equals(command, "appearance", StringComparison.Ordinal) && message.Count == 6)
                {
                    object preference;
                    object theme;
                    object interfaceScale;
                    object language;
                    message.TryGetValue("preference", out preference);
                    message.TryGetValue("theme", out theme);
                    message.TryGetValue("interfaceScale", out interfaceScale);
                    message.TryGetValue("language", out language);
                    LauncherAppearance appearance = LauncherAppearance.Create(preference as string, interfaceScale is int ? (int)interfaceScale : 0, language as string);
                    string resolvedTheme = theme as string;
                    if (appearance == null || (resolvedTheme != "light" && resolvedTheme != "dark"))
                    {
                        return;
                    }
                    onAppearance(appearance, resolvedTheme == "light");
                }
            };
        }
    }
}
