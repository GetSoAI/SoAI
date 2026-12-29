// SoAI Windows launcher ReleaseVersionText [ReleaseVersionText.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System.Text.RegularExpressions;

namespace SoAILauncher
{
    public static class ReleaseVersionText
    {
        private const int MaxLength = 64;
        private static readonly Regex Pattern = new Regex(
            "\\A[0-9]+\\.[0-9]+\\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?\\z",
            RegexOptions.CultureInvariant);

        public static bool IsValid(string value)
        {
            return value != null && value.Length <= MaxLength && Pattern.IsMatch(value);
        }
    }
}
