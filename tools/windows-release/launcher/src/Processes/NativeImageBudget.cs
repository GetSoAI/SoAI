// SoAI Windows launcher NativeImageBudget [NativeImageBudget.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.IO;

namespace SoAILauncher
{
    public static class NativeImageBudget
    {
        public const int SecondsPerImage = 60;
        private static readonly string[] ImageExtensions = new string[] { ".dll", ".exe", ".pyd" };

        public static NativeImageAllowance Calculate(double ordinarySeconds, string[] roots, string[] shallowRoots, string[] excludedNames, int pendingImageCount)
        {
            int count = Math.Max(0, pendingImageCount);
            bool complete = true;
            try
            {
                count += CountImages(roots, shallowRoots, excludedNames);
            }
            catch (IOException)
            {
                complete = false;
            }
            catch (UnauthorizedAccessException)
            {
                complete = false;
            }
            return new NativeImageAllowance(ordinarySeconds + (double)SecondsPerImage * count, ordinarySeconds, count, complete);
        }

        public static int CountImages(string[] roots, string[] shallowRoots, string[] excludedNames)
        {
            HashSet<string> images = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            HashSet<string> excluded = new HashSet<string>(excludedNames ?? new string[0], StringComparer.OrdinalIgnoreCase);
            foreach (string root in roots ?? new string[0])
            {
                CollectImages(root, true, excluded, images);
            }
            foreach (string root in shallowRoots ?? new string[0])
            {
                CollectImages(root, false, excluded, images);
            }
            return images.Count;
        }

        private static void CollectImages(string root, bool recursive, HashSet<string> excluded, HashSet<string> images)
        {
            if (string.IsNullOrWhiteSpace(root))
            {
                return;
            }
            string nativeRoot = LauncherPaths.ToNativeFilesystemPath(root);
            if (File.Exists(nativeRoot))
            {
                AddImage(nativeRoot, images);
                return;
            }
            if (!Directory.Exists(nativeRoot) || IsReparsePoint(nativeRoot))
            {
                return;
            }
            Stack<string> pending = new Stack<string>();
            pending.Push(nativeRoot);
            while (pending.Count > 0)
            {
                string directory = pending.Pop();
                foreach (string file in Directory.GetFiles(directory))
                {
                    AddImage(file, images);
                }
                if (!recursive)
                {
                    continue;
                }
                foreach (string child in Directory.GetDirectories(directory))
                {
                    if (!excluded.Contains(Path.GetFileName(child)) && !IsReparsePoint(child))
                    {
                        pending.Push(child);
                    }
                }
            }
        }

        private static void AddImage(string path, HashSet<string> images)
        {
            string extension = Path.GetExtension(path);
            foreach (string imageExtension in ImageExtensions)
            {
                if (string.Equals(extension, imageExtension, StringComparison.OrdinalIgnoreCase) && !IsReparsePoint(path))
                {
                    images.Add(path);
                    return;
                }
            }
        }

        private static bool IsReparsePoint(string path)
        {
            return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
        }
    }
}
