// SoAI Windows launcher CometSpinnerRaster [CometSpinnerRaster.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Drawing;
using System.Runtime.InteropServices;

namespace SoAILauncher
{
    internal sealed class CometSpinnerRaster : IDisposable
    {
        private const float TrailStartDegrees = 28.0f;
        private const int RasterScale = 4;
        private Bitmap image;
        private string imageKey;

        public Image Resolve(float size, float ring, SplashPalette palette)
        {
            float headRadius = (ring + 1.0f) / 2.0f;
            return Resolve(size, size / 2.0f, ring, size / 2.0f - headRadius, headRadius, palette.SpinnerTrack, palette.Accent);
        }

        public Image ResolveBand(float size, float middleRadius, float band, Color color)
        {
            return Resolve(size, middleRadius + band / 2.0f, band, middleRadius - 0.5f, (band + 1.0f) / 2.0f, Color.Transparent, color);
        }

        private Image Resolve(float size, float outerRadius, float band, float headCenterRadius, float headRadius, Color trackColor, Color activeColor)
        {
            int resolvedSize = Math.Max(1, (int)Math.Ceiling(size * RasterScale));
            float factor = resolvedSize / Math.Max(1.0f, size);
            string key = string.Join(
                "|",
                resolvedSize,
                Math.Round(outerRadius * factor, 2),
                Math.Round(band * factor, 2),
                Math.Round(headCenterRadius * factor, 2),
                Math.Round(headRadius * factor, 2),
                trackColor.ToArgb(),
                activeColor.ToArgb());
            if (image != null && string.Equals(imageKey, key, StringComparison.Ordinal))
            {
                return image;
            }
            Bitmap rendered = Render(resolvedSize, outerRadius * factor, band * factor, headCenterRadius * factor, headRadius * factor, trackColor, activeColor);
            Bitmap previous = image;
            image = rendered;
            imageKey = key;
            if (previous != null)
            {
                previous.Dispose();
            }
            return image;
        }

        private static Bitmap Render(int size, float outerRadius, float band, float headCenterRadius, float headRadius, Color trackColor, Color activeColor)
        {
            Bitmap rendered = new Bitmap(size, size, System.Drawing.Imaging.PixelFormat.Format32bppPArgb);
            try
            {
                int[] pixels = new int[size * size];
                double center = size / 2.0;
                double innerRadius = Math.Max(0.0, outerRadius - band);
                double trackAlpha = trackColor.A / 255.0;
                double activeAlpha = activeColor.A / 255.0;
                for (int row = 0; row < size; row++)
                {
                    double vertical = row + 0.5 - center;
                    double headVertical = vertical + headCenterRadius;
                    for (int column = 0; column < size; column++)
                    {
                        double horizontal = column + 0.5 - center;
                        double distance = Math.Sqrt(horizontal * horizontal + vertical * vertical);
                        double coverage = Math.Max(0.0, Math.Min(1.0, Math.Min(outerRadius - distance + 0.5, distance - innerRadius + 0.5)));
                        if (coverage <= 0.0) continue;
                        double angle = (Math.Atan2(vertical, horizontal) * 180.0 / Math.PI + 450.0) % 360.0;
                        double progress = Math.Max(0.0, (angle - TrailStartDegrees) / (360.0 - TrailStartDegrees));
                        double head = Math.Max(0.0, Math.Min(1.0, headRadius - Math.Sqrt(horizontal * horizontal + headVertical * headVertical) + 0.5));
                        double trailAlpha = activeAlpha * Math.Max(progress * progress, head);
                        double remainingTrackAlpha = trackAlpha * (1.0 - trailAlpha);
                        int alpha = (int)Math.Round(255.0 * coverage * (trailAlpha + remainingTrackAlpha));
                        int red = (int)Math.Round(coverage * (activeColor.R * trailAlpha + trackColor.R * remainingTrackAlpha));
                        int green = (int)Math.Round(coverage * (activeColor.G * trailAlpha + trackColor.G * remainingTrackAlpha));
                        int blue = (int)Math.Round(coverage * (activeColor.B * trailAlpha + trackColor.B * remainingTrackAlpha));
                        pixels[row * size + column] = (alpha << 24) | (red << 16) | (green << 8) | blue;
                    }
                }
                System.Drawing.Imaging.BitmapData bitmapData = rendered.LockBits(new Rectangle(0, 0, size, size), System.Drawing.Imaging.ImageLockMode.WriteOnly, System.Drawing.Imaging.PixelFormat.Format32bppPArgb);
                try
                {
                    Marshal.Copy(pixels, 0, bitmapData.Scan0, pixels.Length);
                }
                finally
                {
                    rendered.UnlockBits(bitmapData);
                }
            }
            catch
            {
                rendered.Dispose();
                throw;
            }
            return rendered;
        }

        public void Dispose()
        {
            if (image != null)
            {
                image.Dispose();
                image = null;
            }
        }
    }
}
