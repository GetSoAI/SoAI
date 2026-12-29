// SoAI Windows launcher SplashPalette [SplashPalette.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System.Drawing;

namespace SoAILauncher
{
    internal sealed class SplashPalette
    {
        public Color Status;
        public Color Detail;
        public Color Failure;
        public Color SpinnerTrack;
        public Color Accent;
        public Color MergedComet;

        public static SplashPalette For(bool light)
        {
            Color text = light ? Color.FromArgb(21, 21, 23) : Color.FromArgb(224, 224, 224);
            SplashPalette palette = new SplashPalette();
            palette.Status = Color.FromArgb(128, text);
            palette.Detail = Color.FromArgb(158, text);
            palette.SpinnerTrack = Color.FromArgb(38, text);
            palette.Failure = light ? Color.FromArgb(160, 40, 40) : Color.FromArgb(225, 140, 140);
            palette.Accent = light ? Color.FromArgb(102, 130, 18) : Color.FromArgb(134, 179, 30);
            palette.MergedComet = light ? Color.FromArgb(189, 189, 189) : Color.FromArgb(77, 77, 77);
            return palette;
        }
    }
}
