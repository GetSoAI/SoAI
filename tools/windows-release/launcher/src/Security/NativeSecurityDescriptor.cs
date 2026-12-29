// SoAI Windows launcher NativeSecurityDescriptor [NativeSecurityDescriptor.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace SoAILauncher
{
    internal sealed class NativeSecurityDescriptor : IDisposable
    {
        public NativeSecurityDescriptor(string descriptor)
        {
            IntPtr handle;
            uint length;
            if (!ConvertStringSecurityDescriptorToSecurityDescriptor(descriptor, 1, out handle, out length))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not prepare a SoAI security descriptor.");
            }
            Handle = handle;
        }

        public IntPtr Handle { get; private set; }

        public void Dispose()
        {
            if (Handle != IntPtr.Zero)
            {
                LocalFree(Handle);
                Handle = IntPtr.Zero;
            }
        }

        [DllImport("advapi32.dll", EntryPoint = "ConvertStringSecurityDescriptorToSecurityDescriptorW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(string descriptor, uint revision, out IntPtr securityDescriptor, out uint securityDescriptorLength);

        [DllImport("kernel32.dll")]
        private static extern IntPtr LocalFree(IntPtr memory);
    }
}
