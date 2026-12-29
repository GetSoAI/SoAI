// SoAI Windows launcher NativeImageAllowance [NativeImageAllowance.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Globalization;

namespace SoAILauncher
{
    public sealed class NativeImageAllowance
    {
        internal NativeImageAllowance(double seconds, double ordinarySeconds, int imageCount, bool inventoryComplete)
        {
            Seconds = seconds;
            OrdinarySeconds = ordinarySeconds;
            ImageCount = imageCount;
            InventoryComplete = inventoryComplete;
        }

        public double Seconds { get; private set; }
        public double OrdinarySeconds { get; private set; }
        public int ImageCount { get; private set; }
        public bool InventoryComplete { get; private set; }
        public int WholeSeconds { get { return (int)Math.Ceiling(Seconds); } }
        public TimeSpan Duration { get { return TimeSpan.FromSeconds(Seconds); } }

        public string DescribeTimeout(string subject)
        {
            string minutes = ((int)Math.Ceiling(Seconds / 60)).ToString(CultureInfo.InvariantCulture);
            return subject + " did not become ready within " + minutes + " minutes." + (ImageCount > 0 ? " Windows security checks of newly installed files can delay the first start." : string.Empty);
        }
    }
}
