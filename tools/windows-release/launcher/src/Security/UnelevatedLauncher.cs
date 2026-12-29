// SoAI Windows launcher UnelevatedLauncher [UnelevatedLauncher.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;

namespace SoAILauncher
{
    internal static class UnelevatedLauncher
    {
        private const string HandoffArgument = "--soai-medium-ui-handoff";
        private const uint PROCESS_CREATE_PROCESS = 0x00000080;
        private const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000;
        private const uint TOKEN_DUPLICATE = 0x00000002;
        private const uint TOKEN_QUERY = 0x00000008;
        private const uint CREATE_SUSPENDED = 0x00000004;
        private const uint CREATE_UNICODE_ENVIRONMENT = 0x00000400;
        private const uint EXTENDED_STARTUPINFO_PRESENT = 0x00080000;
        private const uint FULL_OBJECT_ACCESS = 0x001FFFFF;
        private const int ERROR_BAD_LENGTH = 24;
        private const int ERROR_INSUFFICIENT_BUFFER = 122;
        private const int TOKEN_USER_CLASS = 1;
        private const int TOKEN_PRIMARY_GROUP_CLASS = 5;
        private const int TOKEN_DEFAULT_DACL_CLASS = 6;
        private const int TOKEN_SESSION_ID_CLASS = 12;
        private const int TOKEN_ELEVATION_CLASS = 20;
        private const int TOKEN_INTEGRITY_LEVEL_CLASS = 25;
        private const int SECURITY_IDENTIFICATION = 1;
        private const int SE_KERNEL_OBJECT = 6;
        private const uint OWNER_SECURITY_INFORMATION = 0x00000001;
        private const uint GROUP_SECURITY_INFORMATION = 0x00000002;
        private const uint DACL_SECURITY_INFORMATION = 0x00000004;
        private const uint LABEL_SECURITY_INFORMATION = 0x00000010;
        private const int SYSTEM_MANDATORY_LABEL_NO_WRITE_UP = 0x1;
        private const int SYSTEM_MANDATORY_LABEL_NO_READ_UP = 0x2;
        private const byte SYSTEM_MANDATORY_LABEL_ACE_TYPE = 0x11;
        private const int SE_DACL_PRESENT = 0x0004;
        private const int SE_SACL_PRESENT = 0x0010;
        private const int SE_SELF_RELATIVE = 0x8000;
        private const int DESCRIPTOR_HEADER_LENGTH = 20;
        private const int ACL_HEADER_LENGTH = 8;
        private const int ACE_HEADER_LENGTH = 4;
        private static readonly SecurityIdentifier MediumIntegrity = new SecurityIdentifier("S-1-16-8192");
        private static readonly IntPtr PROC_THREAD_ATTRIBUTE_PARENT_PROCESS = new IntPtr(0x00020000);

        public static bool IsHandoffCommand(string[] args)
        {
            return args != null && Array.Exists(args, delegate(string value) { return string.Equals(value, HandoffArgument, StringComparison.Ordinal); });
        }

        public static string[] CompleteHandoff(string[] args)
        {
            List<string> filtered = new List<string>();
            foreach (string arg in args ?? new string[0])
            {
                if (!string.Equals(arg, HandoffArgument, StringComparison.Ordinal))
                {
                    filtered.Add(arg);
                }
            }
            return filtered.ToArray();
        }

        public static bool TryLaunch(LauncherPaths paths, string image, string[] args)
        {
            try
            {
                if (!string.Equals(LauncherPaths.FromRoot(Path.GetDirectoryName(image)).RootDirectory, paths.RootDirectory, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidOperationException("The SoAI program file is not in its verified installation folder.");
                }
                List<string> forwarded = new List<string>(CompleteHandoff(args));
                forwarded.Add(HandoffArgument);
                StartFromDesktopShell(image, paths.RootDirectory, forwarded.ToArray());
                return true;
            }
            catch (Exception exception)
            {
                LauncherDiagnostics.WriteStartupFailure(paths, exception);
                MessageBox.Show("SoAI could not start in the standard desktop session. Start SoAI from its desktop shortcut.", "SoAI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }
        }

        public static void StartFromDesktopShell(string executable, string workingDirectory, string[] args)
        {
            IntPtr shellProcess = OpenDesktopShell();
            IntPtr shellToken = IntPtr.Zero;
            IntPtr securityDescriptor = IntPtr.Zero;
            IntPtr environment = IntPtr.Zero;
            IntPtr attributeList = IntPtr.Zero;
            IntPtr parentProcessValue = IntPtr.Zero;
            PROCESS_INFORMATION processInformation = new PROCESS_INFORMATION();
            bool attributeListInitialized = false;
            bool processResumed = false;
            try
            {
                if (!OpenProcessToken(shellProcess, TOKEN_QUERY | TOKEN_DUPLICATE, out shellToken))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to inspect the Windows desktop shell token.");
                }
                SecurityIdentifier user;
                int session;
                IntPtr currentToken;
                if (!OpenProcessToken(NativeBackendJob.GetCurrentProcess(), TOKEN_QUERY, out currentToken))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to inspect the SoAI launcher token.");
                }
                try
                {
                    user = ReadTokenSid(currentToken, TOKEN_USER_CLASS);
                    session = ReadTokenInformation(currentToken, TOKEN_SESSION_ID_CLASS, Marshal.ReadInt32);
                }
                finally { CloseHandle(currentToken); }
                RequireStandardDesktopToken(shellToken, user, session, "The Windows desktop shell");
                byte[] descriptor = BuildDesktopObjectSecurity(user, ReadTokenSid(shellToken, TOKEN_PRIMARY_GROUP_CLASS), ReadTokenDefaultDacl(shellToken));
                securityDescriptor = Marshal.AllocHGlobal(descriptor.Length);
                Marshal.Copy(descriptor, 0, securityDescriptor, descriptor.Length);
                SECURITY_ATTRIBUTES processSecurity = new SECURITY_ATTRIBUTES();
                processSecurity.nLength = Marshal.SizeOf(typeof(SECURITY_ATTRIBUTES));
                processSecurity.lpSecurityDescriptor = securityDescriptor;
                SECURITY_ATTRIBUTES threadSecurity = processSecurity;
                if (!CreateEnvironmentBlock(out environment, shellToken, false))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to build the standard desktop user's environment.");
                }
                IntPtr attributeListSize = IntPtr.Zero;
                if (!InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref attributeListSize))
                {
                    int sizingError = Marshal.GetLastWin32Error();
                    if (sizingError != ERROR_INSUFFICIENT_BUFFER || attributeListSize == IntPtr.Zero)
                    {
                        throw new Win32Exception(sizingError, "Failed to size the desktop process attributes.");
                    }
                }
                attributeList = Marshal.AllocHGlobal(attributeListSize);
                if (!InitializeProcThreadAttributeList(attributeList, 1, 0, ref attributeListSize))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to initialize the desktop process attributes.");
                }
                attributeListInitialized = true;
                parentProcessValue = Marshal.AllocHGlobal(IntPtr.Size);
                Marshal.WriteIntPtr(parentProcessValue, shellProcess);
                if (!UpdateProcThreadAttribute(attributeList, 0, PROC_THREAD_ATTRIBUTE_PARENT_PROCESS, parentProcessValue, new IntPtr(IntPtr.Size), IntPtr.Zero, IntPtr.Zero))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to select the Windows desktop shell as the launcher parent.");
                }
                STARTUPINFOEX startupInformation = new STARTUPINFOEX();
                startupInformation.StartupInfo.cb = Marshal.SizeOf(typeof(STARTUPINFOEX));
                startupInformation.AttributeList = attributeList;
                string application = NativeBackendJob.ResolveProcessPath(executable);
                StringBuilder commandLine = new StringBuilder(BackendProcess.Quote(application) + BackendProcess.BuildArgumentString(args));
                if (!CreateProcess(application, commandLine, ref processSecurity, ref threadSecurity, false, CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT, environment, NativeBackendJob.ResolveProcessPath(workingDirectory, true), ref startupInformation, out processInformation))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to start SoAI from the Windows desktop shell.");
                }
                RequireDesktopChild(processInformation, executable, user, session);
                if (ResumeThread(processInformation.hThread) == UInt32.MaxValue)
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to resume SoAI in the standard desktop session.");
                }
                processResumed = true;
            }
            catch (Exception failure)
            {
                if (processInformation.hProcess == IntPtr.Zero || processResumed)
                {
                    throw;
                }
                try
                {
                    NativeBackendJob.StopIncompleteProcess(processInformation.hProcess, "unverified desktop launcher");
                }
                catch (Exception cleanupFailure)
                {
                    throw new AggregateException("SoAI could not start in the standard desktop session, and its suspended launcher could not be stopped.", failure, cleanupFailure);
                }
                throw;
            }
            finally
            {
                if (processInformation.hThread != IntPtr.Zero)
                {
                    CloseHandle(processInformation.hThread);
                }
                if (processInformation.hProcess != IntPtr.Zero)
                {
                    CloseHandle(processInformation.hProcess);
                }
                if (parentProcessValue != IntPtr.Zero)
                {
                    Marshal.FreeHGlobal(parentProcessValue);
                }
                if (attributeListInitialized)
                {
                    DeleteProcThreadAttributeList(attributeList);
                }
                if (attributeList != IntPtr.Zero)
                {
                    Marshal.FreeHGlobal(attributeList);
                }
                if (environment != IntPtr.Zero)
                {
                    DestroyEnvironmentBlock(environment);
                }
                if (securityDescriptor != IntPtr.Zero)
                {
                    Marshal.FreeHGlobal(securityDescriptor);
                }
                if (shellToken != IntPtr.Zero)
                {
                    CloseHandle(shellToken);
                }
                CloseHandle(shellProcess);
            }
        }

        internal static byte[] BuildDesktopObjectSecurity(SecurityIdentifier owner, SecurityIdentifier group, byte[] defaultDacl)
        {
            if (defaultDacl == null || defaultDacl.Length < ACL_HEADER_LENGTH || BitConverter.ToUInt16(defaultDacl, 2) != defaultDacl.Length)
            {
                throw new InvalidOperationException("The Windows desktop shell has no usable default access control list for SoAI's process.");
            }
            new RawAcl(defaultDacl, 0);
            int labelLength = ACE_HEADER_LENGTH + 4 + MediumIntegrity.BinaryLength;
            byte[] systemAcl = new byte[ACL_HEADER_LENGTH + labelLength];
            systemAcl[0] = (byte)GenericAcl.AclRevision;
            BitConverter.GetBytes((ushort)systemAcl.Length).CopyTo(systemAcl, 2);
            BitConverter.GetBytes((ushort)1).CopyTo(systemAcl, 4);
            systemAcl[ACL_HEADER_LENGTH] = SYSTEM_MANDATORY_LABEL_ACE_TYPE;
            BitConverter.GetBytes((ushort)labelLength).CopyTo(systemAcl, ACL_HEADER_LENGTH + 2);
            BitConverter.GetBytes(SYSTEM_MANDATORY_LABEL_NO_WRITE_UP | SYSTEM_MANDATORY_LABEL_NO_READ_UP).CopyTo(systemAcl, ACL_HEADER_LENGTH + ACE_HEADER_LENGTH);
            MediumIntegrity.GetBinaryForm(systemAcl, ACL_HEADER_LENGTH + ACE_HEADER_LENGTH + 4);
            byte[] descriptor = new byte[DESCRIPTOR_HEADER_LENGTH + owner.BinaryLength + group.BinaryLength + systemAcl.Length + defaultDacl.Length];
            descriptor[0] = 1;
            BitConverter.GetBytes((ushort)(SE_DACL_PRESENT | SE_SACL_PRESENT | SE_SELF_RELATIVE)).CopyTo(descriptor, 2);
            int offset = DESCRIPTOR_HEADER_LENGTH;
            BitConverter.GetBytes(offset).CopyTo(descriptor, 4);
            owner.GetBinaryForm(descriptor, offset);
            offset += owner.BinaryLength;
            BitConverter.GetBytes(offset).CopyTo(descriptor, 8);
            group.GetBinaryForm(descriptor, offset);
            offset += group.BinaryLength;
            BitConverter.GetBytes(offset).CopyTo(descriptor, 12);
            systemAcl.CopyTo(descriptor, offset);
            offset += systemAcl.Length;
            BitConverter.GetBytes(offset).CopyTo(descriptor, 16);
            defaultDacl.CopyTo(descriptor, offset);
            return descriptor;
        }

        internal static SecurityIdentifier ReadMandatoryLabel(byte[] descriptor)
        {
            SecurityIdentifier integrity = null;
            int systemAcl = descriptor.Length >= DESCRIPTOR_HEADER_LENGTH && (BitConverter.ToUInt16(descriptor, 2) & SE_SACL_PRESENT) != 0 ? BitConverter.ToInt32(descriptor, 12) : 0;
            if (systemAcl > 0)
            {
                if (systemAcl > descriptor.Length - ACL_HEADER_LENGTH || BitConverter.ToUInt16(descriptor, systemAcl + 2) > descriptor.Length - systemAcl)
                {
                    throw new InvalidOperationException("The SoAI launcher process carries a malformed Windows integrity label.");
                }
                int end = systemAcl + BitConverter.ToUInt16(descriptor, systemAcl + 2);
                int entry = systemAcl + ACL_HEADER_LENGTH;
                for (int index = BitConverter.ToUInt16(descriptor, systemAcl + 4); index > 0; index--)
                {
                    int entryLength = entry <= end - ACE_HEADER_LENGTH ? BitConverter.ToUInt16(descriptor, entry + 2) : 0;
                    if (entryLength < ACE_HEADER_LENGTH || entryLength > end - entry)
                    {
                        throw new InvalidOperationException("The SoAI launcher process carries a malformed Windows integrity label.");
                    }
                    if (descriptor[entry] == SYSTEM_MANDATORY_LABEL_ACE_TYPE)
                    {
                        if (integrity != null || entryLength < ACE_HEADER_LENGTH + 4 + 8 || descriptor[entry + ACE_HEADER_LENGTH + 4] != 1)
                        {
                            throw new InvalidOperationException("The SoAI launcher process carries an ambiguous Windows integrity label.");
                        }
                        integrity = new SecurityIdentifier(descriptor, entry + ACE_HEADER_LENGTH + 4);
                        if (integrity.BinaryLength > entryLength - ACE_HEADER_LENGTH - 4)
                        {
                            throw new InvalidOperationException("The SoAI launcher process carries a malformed Windows integrity label.");
                        }
                    }
                    entry += entryLength;
                }
            }
            if (integrity == null)
            {
                throw new InvalidOperationException("The SoAI launcher process has no explicit Windows integrity label.");
            }
            return integrity;
        }

        private static IntPtr OpenDesktopShell()
        {
            int shellProcessId = ReadDesktopShellProcessId();
            IntPtr shellProcess = OpenProcess(PROCESS_CREATE_PROCESS | PROCESS_QUERY_LIMITED_INFORMATION, false, shellProcessId);
            if (shellProcess == IntPtr.Zero)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to open the Windows desktop shell.");
            }
            try
            {
                if (ReadDesktopShellProcessId() != shellProcessId)
                {
                    throw new InvalidOperationException("The Windows desktop shell changed while SoAI was starting.");
                }
                return shellProcess;
            }
            catch
            {
                CloseHandle(shellProcess);
                throw;
            }
        }

        private static int ReadDesktopShellProcessId()
        {
            IntPtr shellWindow = GetShellWindow();
            if (shellWindow == IntPtr.Zero)
            {
                throw new InvalidOperationException("The Windows desktop shell is not available.");
            }
            int shellProcessId;
            if (GetWindowThreadProcessId(shellWindow, out shellProcessId) == 0 || shellProcessId <= 0)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to identify the Windows desktop shell.");
            }
            return shellProcessId;
        }

        private static void RequireDesktopChild(PROCESS_INFORMATION child, string executable, SecurityIdentifier user, int session)
        {
            if (!string.Equals(Path.GetFullPath(NativeBackendJob.ReadProcessImagePath(child.hProcess)), Path.GetFullPath(executable), StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException("The desktop launcher process does not run the verified SoAI program file.");
            }
            IntPtr token;
            if (!OpenProcessToken(child.hProcess, TOKEN_QUERY | TOKEN_DUPLICATE, out token))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to inspect the desktop launcher token.");
            }
            IntPtr identification = IntPtr.Zero;
            try
            {
                RequireStandardDesktopToken(token, user, session, "The desktop launcher");
                if (!DuplicateToken(token, SECURITY_IDENTIFICATION, out identification))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to prepare the desktop launcher access check.");
                }
                GENERIC_MAPPING processMapping = new GENERIC_MAPPING { GenericRead = 0x00020410, GenericWrite = 0x00020BEA, GenericExecute = 0x00121000, GenericAll = 0x001FFFFF };
                GENERIC_MAPPING threadMapping = new GENERIC_MAPPING { GenericRead = 0x00020048, GenericWrite = 0x00020437, GenericExecute = 0x00121800, GenericAll = 0x001FFFFF };
                RequireUsableObject(child.hProcess, identification, processMapping, "The desktop launcher process");
                RequireUsableObject(child.hThread, identification, threadMapping, "The desktop launcher thread");
            }
            finally
            {
                if (identification != IntPtr.Zero)
                {
                    CloseHandle(identification);
                }
                CloseHandle(token);
            }
        }

        private static void RequireStandardDesktopToken(IntPtr token, SecurityIdentifier user, int session, string subject)
        {
            if (!ReadTokenSid(token, TOKEN_USER_CLASS).Equals(user))
            {
                throw new InvalidOperationException(subject + " belongs to a different Windows user than the SoAI launcher.");
            }
            if (ReadTokenInformation(token, TOKEN_SESSION_ID_CLASS, Marshal.ReadInt32) != session)
            {
                throw new InvalidOperationException(subject + " is in a different Windows session than the SoAI launcher.");
            }
            if (ReadTokenInformation(token, TOKEN_ELEVATION_CLASS, Marshal.ReadInt32) != 0)
            {
                throw new InvalidOperationException(subject + " did not provide a standard-user process token.");
            }
            if (!ReadTokenSid(token, TOKEN_INTEGRITY_LEVEL_CLASS).Equals(MediumIntegrity))
            {
                throw new InvalidOperationException(subject + " does not run at the standard desktop integrity level.");
            }
        }

        private static void RequireUsableObject(IntPtr handle, IntPtr identification, GENERIC_MAPPING mapping, string subject)
        {
            IntPtr owner;
            IntPtr group;
            IntPtr dacl;
            IntPtr sacl;
            IntPtr descriptor;
            uint result = GetSecurityInfo(handle, SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION | GROUP_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION | LABEL_SECURITY_INFORMATION, out owner, out group, out dacl, out sacl, out descriptor);
            if (result != 0)
            {
                throw new Win32Exception((int)result, "Failed to inspect the security of " + subject.ToLowerInvariant() + ".");
            }
            IntPtr privileges = IntPtr.Zero;
            try
            {
                byte[] binary = new byte[GetSecurityDescriptorLength(descriptor)];
                Marshal.Copy(descriptor, binary, 0, binary.Length);
                if (!ReadMandatoryLabel(binary).Equals(MediumIntegrity))
                {
                    throw new InvalidOperationException(subject + " carries an integrity label above the standard desktop level.");
                }
                int privilegeLength = 256;
                privileges = Marshal.AllocHGlobal(privilegeLength);
                uint granted;
                bool allowed;
                if (!AccessCheck(descriptor, identification, FULL_OBJECT_ACCESS, ref mapping, privileges, ref privilegeLength, out granted, out allowed))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to verify access to " + subject.ToLowerInvariant() + ".");
                }
                if (!allowed || granted != FULL_OBJECT_ACCESS)
                {
                    throw new InvalidOperationException(subject + " would not be usable by its own standard desktop token.");
                }
            }
            finally
            {
                if (privileges != IntPtr.Zero)
                {
                    Marshal.FreeHGlobal(privileges);
                }
                LocalFree(descriptor);
            }
        }

        private static SecurityIdentifier ReadTokenSid(IntPtr token, int informationClass)
        {
            return ReadTokenInformation(token, informationClass, delegate(IntPtr buffer) { return new SecurityIdentifier(Marshal.ReadIntPtr(buffer)); });
        }

        private static byte[] ReadTokenDefaultDacl(IntPtr token)
        {
            return ReadTokenInformation(token, TOKEN_DEFAULT_DACL_CLASS, delegate(IntPtr buffer)
            {
                IntPtr acl = Marshal.ReadIntPtr(buffer);
                if (acl == IntPtr.Zero)
                {
                    return null;
                }
                byte[] binary = new byte[(ushort)Marshal.ReadInt16(acl, 2)];
                Marshal.Copy(acl, binary, 0, binary.Length);
                return binary;
            });
        }

        private static T ReadTokenInformation<T>(IntPtr token, int informationClass, Func<IntPtr, T> read)
        {
            int length;
            if (!GetTokenInformation(token, informationClass, IntPtr.Zero, 0, out length))
            {
                int sizingError = Marshal.GetLastWin32Error();
                if ((sizingError != ERROR_INSUFFICIENT_BUFFER && sizingError != ERROR_BAD_LENGTH) || length <= 0)
                {
                    throw new Win32Exception(sizingError, "Failed to read Windows desktop token information.");
                }
            }
            IntPtr buffer = Marshal.AllocHGlobal(length);
            try
            {
                if (!GetTokenInformation(token, informationClass, buffer, length, out length))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to read Windows desktop token information.");
                }
                return read(buffer);
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct STARTUPINFO
        {
            public int cb;
            public string lpReserved;
            public string lpDesktop;
            public string lpTitle;
            public int dwX;
            public int dwY;
            public int dwXSize;
            public int dwYSize;
            public int dwXCountChars;
            public int dwYCountChars;
            public int dwFillAttribute;
            public uint dwFlags;
            public short wShowWindow;
            public short cbReserved2;
            public IntPtr lpReserved2;
            public IntPtr hStdInput;
            public IntPtr hStdOutput;
            public IntPtr hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct STARTUPINFOEX
        {
            public STARTUPINFO StartupInfo;
            public IntPtr AttributeList;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESS_INFORMATION
        {
            public IntPtr hProcess;
            public IntPtr hThread;
            public int dwProcessId;
            public int dwThreadId;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SECURITY_ATTRIBUTES
        {
            public int nLength;
            public IntPtr lpSecurityDescriptor;
            public int bInheritHandle;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct GENERIC_MAPPING
        {
            public uint GenericRead;
            public uint GenericWrite;
            public uint GenericExecute;
            public uint GenericAll;
        }

        [DllImport("user32.dll")]
        private static extern IntPtr GetShellWindow();

        [DllImport("user32.dll", SetLastError = true)]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out int processId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint desiredAccess, bool inheritHandle, int processId);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool OpenProcessToken(IntPtr processHandle, uint desiredAccess, out IntPtr tokenHandle);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool GetTokenInformation(IntPtr tokenHandle, int tokenInformationClass, IntPtr tokenInformation, int tokenInformationLength, out int returnLength);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool DuplicateToken(IntPtr existingToken, int impersonationLevel, out IntPtr duplicateToken);

        [DllImport("advapi32.dll")]
        private static extern uint GetSecurityInfo(IntPtr handle, int objectType, uint securityInformation, out IntPtr owner, out IntPtr group, out IntPtr dacl, out IntPtr sacl, out IntPtr securityDescriptor);

        [DllImport("advapi32.dll")]
        private static extern uint GetSecurityDescriptorLength(IntPtr securityDescriptor);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool AccessCheck(IntPtr securityDescriptor, IntPtr clientToken, uint desiredAccess, ref GENERIC_MAPPING genericMapping, IntPtr privilegeSet, ref int privilegeSetLength, out uint grantedAccess, out bool accessStatus);

        [DllImport("userenv.dll", SetLastError = true)]
        private static extern bool CreateEnvironmentBlock(out IntPtr environment, IntPtr token, bool inherit);

        [DllImport("userenv.dll", SetLastError = true)]
        private static extern bool DestroyEnvironmentBlock(IntPtr environment);

        [DllImport("kernel32.dll")]
        private static extern IntPtr LocalFree(IntPtr memory);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool InitializeProcThreadAttributeList(IntPtr attributeList, int attributeCount, int flags, ref IntPtr size);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool UpdateProcThreadAttribute(IntPtr attributeList, uint flags, IntPtr attribute, IntPtr value, IntPtr size, IntPtr previousValue, IntPtr returnSize);

        [DllImport("kernel32.dll")]
        private static extern void DeleteProcThreadAttributeList(IntPtr attributeList);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateProcess(string applicationName, StringBuilder commandLine, ref SECURITY_ATTRIBUTES processAttributes, ref SECURITY_ATTRIBUTES threadAttributes, bool inheritHandles, uint creationFlags, IntPtr environment, string currentDirectory, ref STARTUPINFOEX startupInformation, out PROCESS_INFORMATION processInformation);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint ResumeThread(IntPtr thread);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);
    }
}
