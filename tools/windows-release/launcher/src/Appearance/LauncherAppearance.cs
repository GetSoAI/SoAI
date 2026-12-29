// SoAI Windows launcher LauncherAppearance [LauncherAppearance.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32;
using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal sealed class LauncherAppearance
    {
        private const string FileName = "launcher-appearance.txt";
        private const int DwmUseImmersiveDarkMode = 20;
        private const int DwmUseImmersiveDarkModeBefore20H1 = 19;
        private const int DwmBorderColor = 34;
        private const int DwmCaptionColor = 35;
        private const int DwmTextColor = 36;
        private const uint SwpNoSize = 0x0001;
        private const uint SwpNoMove = 0x0002;
        private const uint SwpNoZOrder = 0x0004;
        private const uint SwpNoActivate = 0x0010;
        private const uint SwpFrameChanged = 0x0020;

        private LauncherAppearance(string preference, int interfaceScale, string language)
        {
            Preference = preference;
            InterfaceScale = interfaceScale;
            Language = language;
        }

        public string Preference { get; private set; }
        public int InterfaceScale { get; private set; }
        public string Language { get; private set; }

        public bool IsLight
        {
            get
            {
                return string.Equals(Preference, "light", StringComparison.Ordinal)
                    || (string.Equals(Preference, "auto", StringComparison.Ordinal) && SystemUsesLightTheme());
            }
        }

        public static LauncherAppearance Create(string preference, int interfaceScale, string language)
        {
            bool validPreference = string.Equals(preference, "light", StringComparison.Ordinal)
                || string.Equals(preference, "dark", StringComparison.Ordinal)
                || string.Equals(preference, "auto", StringComparison.Ordinal);
            bool validScale = interfaceScale == 50 || interfaceScale == 75 || interfaceScale == 100 || interfaceScale == 125 || interfaceScale == 150;
            return validPreference && validScale && SplashCatalog.IsLanguageCode(language) ? new LauncherAppearance(preference, interfaceScale, language) : null;
        }

        public static LauncherAppearance Load(string stateDirectory)
        {
            string preference = "dark";
            int interfaceScale = 100;
            string language = SplashCatalog.DefaultLanguage;
            try
            {
                string path = Path.Combine(stateDirectory, FileName);
                if (File.Exists(path))
                {
                    foreach (string line in File.ReadAllLines(path))
                    {
                        int separator = line.IndexOf('=');
                        if (separator <= 0)
                        {
                            continue;
                        }
                        string key = line.Substring(0, separator).Trim();
                        string value = line.Substring(separator + 1).Trim();
                        int scale;
                        if (key == "preference")
                        {
                            preference = value;
                        }
                        else if (key == "language")
                        {
                            language = value;
                        }
                        else if (key == "interfaceScale" && int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out scale))
                        {
                            interfaceScale = scale;
                        }
                    }
                }
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
            catch (ArgumentException)
            {
            }
            return Create(preference, interfaceScale, language) ?? new LauncherAppearance("dark", 100, SplashCatalog.DefaultLanguage);
        }

        public bool SameAs(LauncherAppearance other)
        {
            return other != null
                && string.Equals(Preference, other.Preference, StringComparison.Ordinal)
                && InterfaceScale == other.InterfaceScale
                && string.Equals(Language, other.Language, StringComparison.Ordinal);
        }

        public void Save(string stateDirectory)
        {
            try
            {
                Directory.CreateDirectory(stateDirectory);
                File.WriteAllText(
                    Path.Combine(stateDirectory, FileName),
                    "preference=" + Preference + "\ninterfaceScale=" + InterfaceScale.ToString(CultureInfo.InvariantCulture) + "\nlanguage=" + Language + "\n");
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }

        public static Color BackgroundFor(bool light)
        {
            return light ? Color.FromArgb(222, 222, 222) : Color.FromArgb(21, 21, 21);
        }

        public static bool SystemUsesLightTheme()
        {
            try
            {
                object value = Registry.GetValue(
                    "HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                    "AppsUseLightTheme",
                    null);
                return !(value is int) || (int)value != 0;
            }
            catch (Exception)
            {
                return true;
            }
        }

        public static Color CaptionColorFor(bool light)
        {
            return light ? Color.FromArgb(217, 217, 217) : Color.FromArgb(27, 29, 27);
        }

        public static Color CaptionTextColorFor(bool light)
        {
            return light ? Color.FromArgb(15, 15, 17) : Color.FromArgb(230, 230, 230);
        }

        private static int ToColorRef(Color color)
        {
            return color.R | (color.G << 8) | (color.B << 16);
        }

        public static void ApplyToWindow(Form form, bool light)
        {
            if (form == null || form.IsDisposed)
            {
                return;
            }
            form.BackColor = BackgroundFor(light);
            if (!form.IsHandleCreated)
            {
                return;
            }
            int dark = light ? 0 : 1;
            try
            {
                if (DwmSetWindowAttribute(form.Handle, DwmUseImmersiveDarkMode, ref dark, Marshal.SizeOf(typeof(int))) != 0)
                {
                    DwmSetWindowAttribute(form.Handle, DwmUseImmersiveDarkModeBefore20H1, ref dark, Marshal.SizeOf(typeof(int)));
                }
                int caption = ToColorRef(CaptionColorFor(light));
                int text = ToColorRef(CaptionTextColorFor(light));
                DwmSetWindowAttribute(form.Handle, DwmCaptionColor, ref caption, Marshal.SizeOf(typeof(int)));
                DwmSetWindowAttribute(form.Handle, DwmBorderColor, ref caption, Marshal.SizeOf(typeof(int)));
                DwmSetWindowAttribute(form.Handle, DwmTextColor, ref text, Marshal.SizeOf(typeof(int)));
                if (form.Visible)
                {
                    SetWindowPos(form.Handle, IntPtr.Zero, 0, 0, 0, 0, SwpNoSize | SwpNoMove | SwpNoZOrder | SwpNoActivate | SwpFrameChanged);
                }
            }
            catch (DllNotFoundException)
            {
            }
            catch (EntryPointNotFoundException)
            {
            }
        }

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int attributeValue, int attributeSize);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetWindowPos(IntPtr window, IntPtr insertAfter, int x, int y, int width, int height, uint flags);
    }
}
