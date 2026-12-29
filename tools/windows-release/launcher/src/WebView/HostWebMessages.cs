// SoAI Windows launcher HostWebMessages [HostWebMessages.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Web.WebView2.Core;
using System;
using System.Collections.Generic;
using System.Web.Script.Serialization;

namespace SoAILauncher
{
    internal static class HostWebMessages
    {
        private static readonly JavaScriptSerializer Serializer = new JavaScriptSerializer();

        public static bool TryRead(
            CoreWebView2WebMessageReceivedEventArgs eventArgs,
            Func<string, bool> isTrustedSource,
            string channel,
            out Dictionary<string, object> message,
            out string command)
        {
            message = null;
            command = null;
            if (eventArgs == null || !isTrustedSource(eventArgs.Source))
            {
                return false;
            }
            try
            {
                message = Serializer.Deserialize<Dictionary<string, object>>(eventArgs.TryGetWebMessageAsString());
            }
            catch
            {
                message = null;
                return false;
            }
            object channelValue;
            object commandValue;
            if (message == null
                || !message.TryGetValue("channel", out channelValue)
                || !message.TryGetValue("command", out commandValue)
                || !string.Equals(channelValue as string, channel, StringComparison.Ordinal)
                || !(commandValue is string))
            {
                message = null;
                return false;
            }
            command = (string)commandValue;
            return true;
        }
    }
}
