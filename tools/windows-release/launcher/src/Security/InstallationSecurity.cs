// SoAI Windows launcher InstallationSecurity [InstallationSecurity.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;

namespace SoAILauncher
{
    public static class InstallationSecurity
    {
        public const string RootSecurity = "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)";
        public const string DataSecurity = "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)";
        private const uint OWNER_SECURITY_INFORMATION = 0x00000001;
        private const uint DACL_SECURITY_INFORMATION = 0x00000004;
        private const uint UNPROTECTED_DACL_SECURITY_INFORMATION = 0x20000000;
        private const uint SECURING_ACCESS = 0x00020000 | 0x00040000 | 0x00080000;
        private const uint SHARE_ALL = 0x00000007;
        private const uint OPEN_EXISTING = 3;
        private const uint OPEN_ENTRY_ITSELF = 0x02000000 | 0x00200000;
        private const uint FILE_ATTRIBUTE_DIRECTORY = 0x00000010;
        private const uint FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400;
        private const uint TOKEN_ADJUST_PRIVILEGES = 0x0020;
        private const uint TOKEN_QUERY = 0x0008;
        private const uint SE_PRIVILEGE_ENABLED = 0x00000002;
        private const int ERROR_NOT_ALL_ASSIGNED = 1300;
        private const int ERROR_FILE_NOT_FOUND = 2;
        private const int ERROR_PATH_NOT_FOUND = 3;
        private const int ERROR_NO_MORE_FILES = 18;
        private static readonly string[] SecuringPrivileges = { "SeBackupPrivilege", "SeRestorePrivilege", "SeTakeOwnershipPrivilege" };

        public static string RecordPath(string rootDirectory)
        {
            return Path.Combine(rootDirectory, "data", "state", "windows-file-access-v1.txt");
        }

        public static void Protect(string path, string securityDescriptor)
        {
            using (NativeSecurityDescriptor descriptor = new NativeSecurityDescriptor(securityDescriptor))
            {
                uint information = DACL_SECURITY_INFORMATION;
                if (securityDescriptor.StartsWith("O:", StringComparison.Ordinal))
                {
                    information |= OWNER_SECURITY_INFORMATION;
                }
                if (!SetFileSecurity(LauncherPaths.ToNativeFilesystemPath(path), information, descriptor.Handle))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not apply the SoAI permissions to " + path + ".");
                }
            }
        }

        internal static string GuestRuntimeSecurity(string serviceSid)
        {
            return "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;0x1201bf;;;" + serviceSid
                + ")(A;OICIIO;0x1301bf;;;" + serviceSid + ")";
        }

        private static string AccessRules(RawSecurityDescriptor descriptor)
        {
            descriptor.SetFlags(descriptor.ControlFlags & ~(ControlFlags.DiscretionaryAclAutoInherited
                | ControlFlags.DiscretionaryAclAutoInheritRequired));
            return descriptor.GetSddlForm(AccessControlSections.Access);
        }

        private static string GuestChildSecurity(string serviceSid, bool directory)
        {
            return InheritedSecurity(DataSecurity + "(A;OICI;0x1301bf;;;" + serviceSid + ")",
                directory ? ";OICIID;" : ";ID;");
        }

        internal static bool RequiresGuestRepair(RawSecurityDescriptor current, string serviceSid, bool root, bool directory)
        {
            if (current.Owner == null || (!current.Owner.IsWellKnown(WellKnownSidType.LocalSystemSid)
                && !current.Owner.IsWellKnown(WellKnownSidType.BuiltinAdministratorsSid)))
            {
                throw new UnauthorizedAccessException("Unexpected guest storage owner.");
            }
            string expected = root ? GuestRuntimeSecurity(serviceSid) : GuestChildSecurity(serviceSid, directory);
            string actual = AccessRules(current);
            if (actual == AccessRules(new RawSecurityDescriptor(expected))) { return false; }
            string reset = InheritedSecurity(DataSecurity, directory ? ";OICIID;" : ";ID;");
            if (actual != AccessRules(new RawSecurityDescriptor(reset)))
            {
                throw new UnauthorizedAccessException("Unexpected guest storage permissions.");
            }
            return true;
        }

        internal static void EnsureGuestRuntimeAccess(string storage, string serviceSid)
        {
            string native = LauncherPaths.ToNativeFilesystemPath(storage);
            string security = GuestRuntimeSecurity(serviceSid);
            DirectorySecurity existing = Directory.GetAccessControl(native);
            if (!RequiresGuestRepair(new RawSecurityDescriptor(existing.GetSecurityDescriptorBinaryForm(), 0), serviceSid, true, true))
            {
                return;
            }
            List<SafeFileHandle> retained = new List<SafeFileHandle>();
            List<KeyValuePair<SafeFileHandle, bool>> repairs = new List<KeyValuePair<SafeFileHandle, bool>>();
            try
            {
                Stack<string> pending = new Stack<string>();
                pending.Push(native);
                while (pending.Count != 0)
                {
                    string parent = pending.Pop();
                    foreach (string name in ListDirectory(parent))
                    {
                        string child = parent + @"\" + name;
                        SafeFileHandle entry = NativeFilesystemHandles.CreateFile(child, 0x80 | SECURING_ACCESS, 1, IntPtr.Zero,
                            OPEN_EXISTING, OPEN_ENTRY_ITSELF, IntPtr.Zero);
                        retained.Add(entry);
                        NativeFilesystemHandles.FileHandleInformation information;
                        if (entry.IsInvalid || !NativeFilesystemHandles.GetFileInformationByHandle(entry, out information)
                            || (information.Attributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0)
                        {
                            throw new InvalidOperationException("Guest storage cannot be verified.");
                        }
                        bool directory = (information.Attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
                        if (!directory && information.Links != 1)
                        {
                            throw new InvalidOperationException("Guest storage contains a linked file.");
                        }
                        if (directory) { pending.Push(child); }
                        FileSystemSecurity permissions = directory ? (FileSystemSecurity)Directory.GetAccessControl(child) : File.GetAccessControl(child);
                        if (RequiresGuestRepair(new RawSecurityDescriptor(permissions.GetSecurityDescriptorBinaryForm(), 0),
                            serviceSid, false, directory))
                        {
                            repairs.Add(new KeyValuePair<SafeFileHandle, bool>(entry, directory));
                        }
                    }
                }
                using (NativeSecurityDescriptor folder = new NativeSecurityDescriptor(GuestChildSecurity(serviceSid, true)))
                using (NativeSecurityDescriptor file = new NativeSecurityDescriptor(GuestChildSecurity(serviceSid, false)))
                {
                    foreach (KeyValuePair<SafeFileHandle, bool> repair in repairs)
                    {
                        if (!SetKernelObjectSecurity(repair.Key, DACL_SECURITY_INFORMATION | UNPROTECTED_DACL_SECURITY_INFORMATION,
                            repair.Value ? folder.Handle : file.Handle))
                        {
                            throw new Win32Exception(Marshal.GetLastWin32Error(), "Guest storage permissions were not restored.");
                        }
                    }
                }
                Protect(storage, security);
                DirectorySecurity restored = Directory.GetAccessControl(native);
                if (RequiresGuestRepair(new RawSecurityDescriptor(restored.GetSecurityDescriptorBinaryForm(), 0), serviceSid, true, true))
                {
                    throw new UnauthorizedAccessException("Guest storage permissions were not restored.");
                }
            }
            finally
            {
                foreach (SafeFileHandle handle in retained) { handle.Dispose(); }
            }
        }

        public static void ResetTree(string installationRoot, string path, string parentSecurity)
        {
            EnableSecuringPrivileges();
            using (NativeSecurityDescriptor container = new NativeSecurityDescriptor(InheritedSecurity(parentSecurity, ";OICIID;")))
            using (NativeSecurityDescriptor leaf = new NativeSecurityDescriptor(InheritedSecurity(parentSecurity, ";ID;")))
            {
                string boundary;
                using (SafeFileHandle root = OpenEntry(LauncherPaths.ToNativeFilesystemPath(installationRoot), false))
                {
                    boundary = FinalPath(root, installationRoot).TrimEnd('\\') + "\\";
                }
                Stack<string> pending = new Stack<string>();
                string initialPath = LauncherPaths.ToNativeFilesystemPath(path);
                pending.Push(initialPath);
                while (pending.Count > 0)
                {
                    string current = pending.Pop();
                    bool entryWasEnumerated = !string.Equals(current, initialPath, StringComparison.OrdinalIgnoreCase);
                    using (SafeFileHandle entry = OpenEntry(current, entryWasEnumerated))
                    {
                        if (entry.IsInvalid) { continue; }
                        NativeFilesystemHandles.FileHandleInformation information;
                        if (!NativeFilesystemHandles.GetFileInformationByHandle(entry, out information))
                        {
                            throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not inspect " + current + " to secure it.");
                        }
                        if (!FinalPath(entry, current).StartsWith(boundary, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidOperationException(current + " leads outside the SoAI installation, so SoAI did not change its permissions.");
                        }
                        bool directory = (information.Attributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
                        if (!SetKernelObjectSecurity(entry, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION | UNPROTECTED_DACL_SECURITY_INFORMATION, directory ? container.Handle : leaf.Handle))
                        {
                            throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not apply the SoAI permissions to " + current + ".");
                        }
                        if (directory && (information.Attributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0)
                        {
                            foreach (string name in ListDirectory(current))
                            {
                                pending.Push(current + "\\" + name);
                            }
                        }
                    }
                }
            }
        }

        private static string InheritedSecurity(string parentSecurity, string inheritedFlags)
        {
            if (parentSecurity.IndexOf("D:P(", StringComparison.Ordinal) < 0)
            {
                throw new ArgumentException("SoAI permissions must protect the folder that children inherit from.");
            }
            return parentSecurity.Replace("D:P(", "D:AI(").Replace(";OICI;", inheritedFlags);
        }

        private static SafeFileHandle OpenEntry(string nativePath, bool entryWasEnumerated)
        {
            SafeFileHandle handle = NativeFilesystemHandles.CreateFile(nativePath, SECURING_ACCESS, SHARE_ALL, IntPtr.Zero, OPEN_EXISTING, OPEN_ENTRY_ITSELF, IntPtr.Zero);
            if (handle.IsInvalid)
            {
                int error = Marshal.GetLastWin32Error();
                if (entryWasEnumerated && (error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND))
                {
                    return handle;
                }
                handle.Dispose();
                throw new Win32Exception(error, "Windows could not open " + nativePath + " to secure it.");
            }
            return handle;
        }

        private static string FinalPath(SafeFileHandle handle, string path)
        {
            StringBuilder buffer = new StringBuilder(1024);
            uint length = GetFinalPathNameByHandle(handle, buffer, (uint)buffer.Capacity, 0);
            if (length >= buffer.Capacity)
            {
                buffer = new StringBuilder((int)length + 1);
                length = GetFinalPathNameByHandle(handle, buffer, (uint)buffer.Capacity, 0);
            }
            if (length == 0 || length >= buffer.Capacity)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not resolve where " + path + " is stored.");
            }
            return buffer.ToString();
        }

        private static List<string> ListDirectory(string nativeDirectory)
        {
            List<string> names = new List<string>();
            SECURING_FIND_DATA data;
            IntPtr search = FindFirstFileEx(nativeDirectory + "\\*", 1, out data, 0, IntPtr.Zero, 2);
            if (search == new IntPtr(-1))
            {
                int error = Marshal.GetLastWin32Error();
                if (error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND)
                {
                    return names;
                }
                throw new Win32Exception(error, "Windows could not list " + nativeDirectory + " to secure it.");
            }
            try
            {
                do
                {
                    if (data.FileName != "." && data.FileName != "..")
                    {
                        names.Add(data.FileName);
                    }
                }
                while (FindNextFile(search, out data));
                int error = Marshal.GetLastWin32Error();
                if (error != ERROR_NO_MORE_FILES)
                {
                    throw new Win32Exception(error, "Windows could not list " + nativeDirectory + " to secure it.");
                }
            }
            finally
            {
                FindClose(search);
            }
            return names;
        }

        private static void EnableSecuringPrivileges()
        {
            IntPtr token;
            using (Process current = Process.GetCurrentProcess())
            {
                if (!OpenProcessToken(current.Handle, TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, out token))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not prepare SoAI to secure its files.");
                }
            }
            try
            {
                foreach (string privilege in SecuringPrivileges)
                {
                    SECURING_PRIVILEGE state = new SECURING_PRIVILEGE();
                    state.Count = 1;
                    state.Attributes = SE_PRIVILEGE_ENABLED;
                    if (!LookupPrivilegeValue(null, privilege, out state.Luid)
                        || !AdjustTokenPrivileges(token, false, ref state, 0, IntPtr.Zero, IntPtr.Zero))
                    {
                        throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not prepare SoAI to secure its files.");
                    }
                    if (Marshal.GetLastWin32Error() == ERROR_NOT_ALL_ASSIGNED)
                    {
                        throw new InvalidOperationException("Securing SoAI files requires administrator access.");
                    }
                }
            }
            finally
            {
                CloseHandle(token);
            }
        }

        [StructLayout(LayoutKind.Sequential, Pack = 4)]
        private struct SECURING_PRIVILEGE
        {
            public uint Count;
            public long Luid;
            public uint Attributes;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct SECURING_FIND_DATA
        {
            public uint Attributes;
            public System.Runtime.InteropServices.ComTypes.FILETIME Created;
            public System.Runtime.InteropServices.ComTypes.FILETIME Accessed;
            public System.Runtime.InteropServices.ComTypes.FILETIME Modified;
            public uint SizeHigh;
            public uint SizeLow;
            public uint Reserved0;
            public uint Reserved1;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
            public string FileName;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 14)]
            public string AlternateFileName;
        }

        [DllImport("kernel32.dll", EntryPoint = "FindFirstFileExW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr FindFirstFileEx(string fileName, int informationLevel, out SECURING_FIND_DATA data, int searchOperation, IntPtr searchFilter, uint additionalFlags);

        [DllImport("kernel32.dll", EntryPoint = "FindNextFileW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool FindNextFile(IntPtr search, out SECURING_FIND_DATA data);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool FindClose(IntPtr search);

        [DllImport("kernel32.dll", EntryPoint = "GetFinalPathNameByHandleW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint GetFinalPathNameByHandle(SafeFileHandle file, StringBuilder path, uint length, uint flags);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetKernelObjectSecurity(SafeFileHandle handle, uint securityInformation, IntPtr securityDescriptor);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);

        [DllImport("advapi32.dll", EntryPoint = "LookupPrivilegeValueW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool LookupPrivilegeValue(string system, string name, out long luid);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool AdjustTokenPrivileges(IntPtr token, bool disableAll, ref SECURING_PRIVILEGE state, uint length, IntPtr previous, IntPtr returnLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool CloseHandle(IntPtr handle);

        public static bool IsSecured(string rootDirectory)
        {
            string record = RecordPath(rootDirectory);
            if (!File.Exists(record) || (File.GetAttributes(record) & FileAttributes.ReparsePoint) != 0)
            {
                return false;
            }
            SecurityIdentifier owner = (SecurityIdentifier)File.GetAccessControl(record, AccessControlSections.Owner).GetOwner(typeof(SecurityIdentifier));
            return owner.IsWellKnown(WellKnownSidType.LocalSystemSid) || owner.IsWellKnown(WellKnownSidType.BuiltinAdministratorsSid);
        }

        public static void CompleteSecuring(string rootDirectory)
        {
            string record = RecordPath(rootDirectory);
            Directory.CreateDirectory(Path.GetDirectoryName(record));
            if (File.Exists(record))
            {
                File.Delete(record);
            }
            File.WriteAllText(record, "secured\n", new UTF8Encoding(false));
            if (!IsSecured(rootDirectory))
            {
                throw new InvalidOperationException("The SoAI file access record could not be verified at " + record + ".");
            }
        }

        [DllImport("advapi32.dll", EntryPoint = "SetFileSecurityW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetFileSecurity(string fileName, uint securityInformation, IntPtr securityDescriptor);
    }
}
