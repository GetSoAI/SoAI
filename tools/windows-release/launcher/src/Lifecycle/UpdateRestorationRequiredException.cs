// SoAI Windows launcher UpdateRestorationRequiredException [UpdateRestorationRequiredException.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;

namespace SoAILauncher
{
    internal sealed class UpdateRestorationRequiredException : Exception
    {
        public UpdateRestorationRequiredException(string transactionPath)
            : base("SoAI must restore the previous version after an interrupted update.")
        {
            TransactionPath = transactionPath;
        }

        public string TransactionPath { get; private set; }
    }
}
