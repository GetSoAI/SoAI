// SoAI Windows launcher InstallationSecurityRequiredException [InstallationSecurityRequiredException.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;

namespace SoAILauncher
{
    internal sealed class InstallationSecurityRequiredException : Exception
    {
        public InstallationSecurityRequiredException()
            : base("SoAI could not finish securing its installation after the update. Restart SoAI to complete the installation.")
        {
        }
    }
}
