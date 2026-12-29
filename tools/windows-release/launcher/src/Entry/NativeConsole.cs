// SoAI Windows launcher NativeConsole [NativeConsole.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace SoAILauncher
{
    internal static class NativeConsole
    {
        private const int ATTACH_PARENT_PROCESS = -1;

        public static void UseStrictUtf8StandardStreams()
        {
            UTF8Encoding commandEncoding = new UTF8Encoding(false, true);
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), commandEncoding) { AutoFlush = true });
            Console.SetError(new StreamWriter(Console.OpenStandardError(), commandEncoding) { AutoFlush = true });
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(int dwProcessId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AllocConsole();

        [DllImport("kernel32.dll", EntryPoint = "GetStdHandle", SetLastError = true)]
        private static extern IntPtr ReadStandardHandle(int stream);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint GetFileType(IntPtr handle);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetStdHandle(int stream, IntPtr handle);

        public static void AttachPreservingRedirectedStreams()
        {
            Dictionary<int, IntPtr> redirected = new Dictionary<int, IntPtr>();
            foreach (int stream in new int[] { -10, -11, -12 })
            {
                IntPtr handle = ReadStandardHandle(stream);
                uint type = GetFileType(handle);
                if (type == 1 || type == 3) { redirected.Add(stream, handle); }
            }
            AttachOrCreate();
            foreach (KeyValuePair<int, IntPtr> stream in redirected)
            {
                if (!SetStdHandle(stream.Key, stream.Value)) { throw new Win32Exception(Marshal.GetLastWin32Error(), "Redirected console streams could not be retained."); }
            }
        }

        public static void AttachOrCreate()
        {
            if (!AttachConsole(ATTACH_PARENT_PROCESS))
            {
                AllocConsole();
            }
        }
    }
}
