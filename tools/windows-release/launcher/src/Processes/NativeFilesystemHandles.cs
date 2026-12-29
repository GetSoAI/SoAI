// SoAI Windows launcher NativeFilesystemHandles [NativeFilesystemHandles.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    public static class NativeFilesystemHandles
    {
        public static void CopyInstallerRollbackEntry(string source, string destination)
        {
            source = LauncherPaths.ToNativeFilesystemPath(source, preservePhysicalName: true);
            destination = LauncherPaths.ToNativeFilesystemPath(destination, preservePhysicalName: true);
            using (SafeFileHandle retained = CreateFile(source, 0x80000000, 1, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero))
            {
                FileHandleInformation information;
                if (retained.IsInvalid || !GetFileInformationByHandle(retained, out information))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Installer rollback source could not be retained: " + source);
                }
                if ((information.Attributes & 0x400) != 0)
                {
                    throw new InvalidOperationException("Installer preservation encountered a reparse point; original state was not replaced.");
                }
                uint destinationAttributes = GetFileAttributes(destination);
                if (destinationAttributes == uint.MaxValue)
                {
                    int failure = Marshal.GetLastWin32Error();
                    if (failure != 2 && failure != 3)
                    {
                        throw new Win32Exception(failure, "Installer rollback destination could not be inspected: " + destination);
                    }
                }
                else if ((destinationAttributes & 0x400) != 0)
                {
                    throw new InvalidOperationException("Installer rollback destination cannot be a reparse point.");
                }
                if ((information.Attributes & 0x10) != 0)
                {
                    Directory.CreateDirectory(destination);
                    CopyDiscretionaryAcl(source, destination);
                    Parallel.ForEach(Directory.EnumerateFiles(source), new ParallelOptions { MaxDegreeOfParallelism = 4 }, child =>
                    {
                        CopyInstallerRollbackEntry(child, Path.Combine(destination, Path.GetFileName(child)));
                    });
                    foreach (string child in Directory.EnumerateDirectories(source))
                    {
                        CopyInstallerRollbackEntry(child, Path.Combine(destination, Path.GetFileName(child)));
                    }
                    return;
                }
                Directory.CreateDirectory(Path.GetDirectoryName(destination));
                if (destinationAttributes != uint.MaxValue && (destinationAttributes & 3) != 0)
                {
                    uint writableAttributes = destinationAttributes & ~3u;
                    File.SetAttributes(destination, writableAttributes == 0 ? FileAttributes.Normal : (FileAttributes)writableAttributes);
                }
                File.Copy(source, destination, true);
                CopyDiscretionaryAcl(source, destination);
            }
        }

        public static void CopyDiscretionaryAcl(string source, string destination)
        {
            if (Directory.Exists(source))
            {
                DirectorySecurity security = Directory.GetAccessControl(source, AccessControlSections.Access);
                security.SetSecurityDescriptorSddlForm(security.GetSecurityDescriptorSddlForm(AccessControlSections.Access), AccessControlSections.Access);
                Directory.SetAccessControl(destination, security);
            }
            else
            {
                FileSecurity security = File.GetAccessControl(source, AccessControlSections.Access);
                security.SetSecurityDescriptorSddlForm(security.GetSecurityDescriptorSddlForm(AccessControlSections.Access), AccessControlSections.Access);
                File.SetAccessControl(destination, security);
            }
        }

        internal sealed class InstallerGateBusyException : InvalidOperationException
        {
            internal InstallerGateBusyException() : base("Another SoAI installer or repair operation is active.") { }
        }

        internal sealed class InstallationLease : IDisposable
        {
            private Mutex gate;
            private readonly List<SafeFileHandle> ancestors = new List<SafeFileHandle>();
            private readonly string root;
            private string lockDirectory;
            private string token;
            private string ownerPid;
            private string ownerStartMs;
            internal bool IsOwner { get { return token != null; } }
            internal bool RetainForRecovery;

            internal InstallationLease(string installationRoot, bool sourcePreparation = false)
            {
                root = Path.GetFullPath(installationRoot);
                gate = OpenInstallerBootstrapGate(root);
                try
                {
                    bool driveChildTarget = !sourcePreparation &&
                        String.Equals(Path.GetDirectoryName(root), Path.GetPathRoot(root), StringComparison.OrdinalIgnoreCase);
                    InitialUserProvisioningCommand.RequireTrustedAncestors(
                        driveChildTarget ? Path.Combine(root, "soai.exe") : root);
                    ancestors.AddRange(RetainDirectoryAncestors(root));
                    if (!String.IsNullOrEmpty(Environment.GetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_PATH"))) { return; }
                    string data = Path.Combine(root, "data");
                    string state = Path.Combine(data, "state");
                    string locks = Path.Combine(state, "locks");
                    string admissionRoot = Path.Combine(data, "locks");
                    foreach (string directory in new string[] { data, state, locks, admissionRoot })
                    {
                        if (!Directory.Exists(LauncherPaths.ToNativeFilesystemPath(directory)))
                        { CreateProtectedDirectory(directory, "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"); }
                        InitialUserProvisioningCommand.RequireTrustedAncestors(directory);
                        ancestors.AddRange(RetainDirectoryAncestors(directory));
                    }
                    string admissionPath = Path.Combine(admissionRoot, "soai.installation.transaction.lock");
                    InitialUserProvisioningCommand.RequireTrustedAncestors(admissionPath);
                    using (FileStream admission = OpenAdmissionFile(admissionPath))
                    {
                        Stopwatch wait = Stopwatch.StartNew();
                        while (true)
                        {
                            try { admission.Lock(0, 1); break; }
                            catch (IOException)
                            {
                                if (wait.ElapsedMilliseconds >= 30000) { throw; }
                                Thread.Sleep(50);
                            }
                        }
                        InitialUserProvisioningCommand.RequireNoTransactions(root, !sourcePreparation);
                        lockDirectory = Path.Combine(locks, "soai.install.lock.d");
                        string runtimeDirectory = Path.Combine(locks, "soai.runtime.lock.d");
                        RecoverAbandonedInstallLock(lockDirectory);
                        RecoverAbandonedInstallLock(runtimeDirectory);
                        if (Directory.Exists(LauncherPaths.ToNativeFilesystemPath(lockDirectory)) || Directory.Exists(LauncherPaths.ToNativeFilesystemPath(runtimeDirectory)))
                        { throw new InvalidOperationException("Another installation or startup owns SoAI. Stop it before running repair."); }
                        using (Process current = Process.GetCurrentProcess())
                        {
                            ownerPid = current.Id.ToString(CultureInfo.InvariantCulture);
                            double started = current.StartTime.ToUniversalTime().ToFileTimeUtc() / 10000000.0 - 11644473600.0;
                            ownerStartMs = ((long)Math.Floor(started * 1000.0)).ToString(CultureInfo.InvariantCulture);
                            byte[] random = new byte[32];
                            using (System.Security.Cryptography.RandomNumberGenerator generator = System.Security.Cryptography.RandomNumberGenerator.Create()) { generator.GetBytes(random); }
                            string publishedToken = BitConverter.ToString(random).Replace("-", "").ToLowerInvariant();
                            CreateProtectedDirectory(lockDirectory, "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)");
                            WriteNewDurableFile(Path.Combine(lockDirectory, "pid"), ownerPid + "\n");
                            WriteNewDurableFile(Path.Combine(lockDirectory, "token"), publishedToken + "\n");
                            WriteNewDurableFile(Path.Combine(lockDirectory, "owner-start-ms"), ownerStartMs + "\n");
                            token = publishedToken;
                            Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_PATH", lockDirectory);
                            Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_TOKEN", token);
                            Environment.SetEnvironmentVariable("SOAI_INSTALL_LOCK_OWNER_START_MS", ownerStartMs);
                        }
                    }
                    string marker = Path.Combine(root, ".soai_install_in_progress");
                    if (!File.Exists(LauncherPaths.ToNativeFilesystemPath(marker))) { WriteNewDurableFile(marker, "installing\n"); }
                }
                catch { Dispose(); throw; }
            }

            internal void Complete()
            {
                if (IsOwner) { File.Delete(LauncherPaths.ToNativeFilesystemPath(Path.Combine(root, ".soai_install_in_progress"))); }
            }

            public void Dispose()
            {
                if (RetainForRecovery) { return; }
                try
                {
                    if (token != null)
                    {
                        string nativeLockDirectory = LauncherPaths.ToNativeFilesystemPath(lockDirectory);
                        string[] entries = Directory.GetFileSystemEntries(nativeLockDirectory);
                        if (entries.Length != 3
                            || !File.Exists(Path.Combine(nativeLockDirectory, "owner-start-ms"))
                            || !File.Exists(Path.Combine(nativeLockDirectory, "token"))
                            || !File.Exists(Path.Combine(nativeLockDirectory, "pid")))
                        {
                            throw new InvalidOperationException("Installation ownership storage contains unknown or incomplete evidence; its contents have been retained.");
                        }
                        string actualToken = File.ReadAllText(Path.Combine(nativeLockDirectory, "token")).Trim();
                        string actualPid = File.ReadAllText(Path.Combine(nativeLockDirectory, "pid")).Trim();
                        string actualOwnerStartMs = File.ReadAllText(Path.Combine(nativeLockDirectory, "owner-start-ms")).Trim();
                        if (actualToken != token || actualPid != ownerPid || actualOwnerStartMs != ownerStartMs) { throw new InvalidOperationException("Installation ownership changed; its evidence has been retained."); }
                        foreach (string name in new string[] { "owner-start-ms", "token", "pid" }) { File.Delete(LauncherPaths.ToNativeFilesystemPath(Path.Combine(lockDirectory, name))); }
                        Directory.Delete(LauncherPaths.ToNativeFilesystemPath(lockDirectory));
                        token = null;
                        foreach (string name in new string[] { "SOAI_INSTALL_LOCK_HELD_PATH", "SOAI_INSTALL_LOCK_HELD_TOKEN", "SOAI_INSTALL_LOCK_OWNER_START_MS" }) { Environment.SetEnvironmentVariable(name, null); }
                    }
                }
                finally
                {
                    foreach (SafeFileHandle handle in ancestors) { handle.Dispose(); }
                    ancestors.Clear();
                    if (gate != null) { gate.Dispose(); gate = null; }
                }
            }
        }

        public static Mutex OpenInstallerBootstrapGate(string installationRoot, bool allowInherited = true)
        {
            installationRoot = Path.GetFullPath(installationRoot);
            string lockPath = Environment.GetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_PATH");
            string token = Environment.GetEnvironmentVariable("SOAI_INSTALL_LOCK_HELD_TOKEN");
            string inheritedStart = Environment.GetEnvironmentVariable("SOAI_INSTALL_LOCK_OWNER_START_MS");
            if (string.IsNullOrEmpty(lockPath) && (!string.IsNullOrEmpty(token) || !string.IsNullOrEmpty(inheritedStart)))
            {
                throw new InvalidOperationException("Installer handoff ownership is incomplete.");
            }
            if (!allowInherited && !string.IsNullOrEmpty(lockPath))
            {
                throw new InvalidOperationException("Provisioning cannot inherit an installation operation. Use the installed launcher from a separate privileged terminal.");
            }
            if (!string.IsNullOrEmpty(lockPath))
            {
                string expectedPath = Path.Combine(installationRoot, "data", "state", "locks", "soai.install.lock.d");
                long expectedStart;
                int ownerPid;
                if (!string.Equals(Path.GetFullPath(lockPath), expectedPath, StringComparison.OrdinalIgnoreCase)
                    || token == null || token.Length != 64
                    || !long.TryParse(inheritedStart, NumberStyles.None, CultureInfo.InvariantCulture, out expectedStart)
                    || !int.TryParse(File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(lockPath, "pid"))).Trim(), out ownerPid))
                {
                    throw new InvalidOperationException("Installer handoff ownership is invalid.");
                }
                string storedToken = File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(lockPath, "token"))).Trim();
                long storedStart;
                if (!long.TryParse(File.ReadAllText(LauncherPaths.ToNativeFilesystemPath(Path.Combine(lockPath, "owner-start-ms"))).Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out storedStart)
                    || storedStart != expectedStart)
                {
                    throw new InvalidOperationException("Installer handoff ownership birth does not match its protected record.");
                }
                int difference = storedToken.Length ^ token.Length;
                for (int index = 0; index < token.Length; index++)
                {
                    if (index < storedToken.Length) { difference |= token[index] ^ storedToken[index]; }
                    if ((token[index] < '0' || token[index] > '9') && (token[index] < 'a' || token[index] > 'f')) { difference |= 1; }
                }
                if (difference != 0 || !IsInstallationOwnerInProcessChain(ownerPid, expectedStart))
                {
                    throw new InvalidOperationException("Installer handoff does not identify a live ancestor process.");
                }
                return Mutex.OpenExisting("Global\\SoAI.WindowsInstaller.V1");
            }
            bool created;
            Mutex gate = new Mutex(false, "Global\\SoAI.WindowsInstaller.V1", out created);
            if (!created)
            {
                gate.Dispose();
                throw new InstallerGateBusyException();
            }
            return gate;
        }

        private static bool IsInstallationOwnerInProcessChain(int ownerPid, long expectedStart)
        {
            List<Process> retainedProcesses = new List<Process>();
            HashSet<int> visited = new HashSet<int>();
            try
            {
                Process process = Process.GetCurrentProcess();
                retainedProcesses.Add(process);
                DateTime descendantBirth = process.StartTime.ToUniversalTime();
                while (visited.Add(process.Id))
                {
                    if (process.Handle == IntPtr.Zero) { return false; }
                    DateTime processBirth = process.StartTime.ToUniversalTime();
                    if (process.HasExited || processBirth > descendantBirth)
                    {
                        return false;
                    }
                    if (process.Id == ownerPid)
                    {
                        double seconds = processBirth.ToFileTimeUtc() / 10000000.0 - 11644473600.0;
                        if ((long)Math.Floor(seconds * 1000.0) != expectedStart)
                        {
                            return false;
                        }
                        foreach (Process retained in retainedProcesses)
                        {
                            if (retained.HasExited) { return false; }
                        }
                        return true;
                    }
                    int parentPid = GetParentProcessId(process);
                    if (parentPid <= 0) { return false; }
                    descendantBirth = processBirth;
                    process = Process.GetProcessById(parentPid);
                    retainedProcesses.Add(process);
                }
                return false;
            }
            finally
            {
                foreach (Process retained in retainedProcesses) { retained.Dispose(); }
            }
        }

        public static int GetParentProcessId(Process process)
        {
            INSTALL_PROCESS_IDENTITY identity;
            int returnedLength;
            int status = QueryInstallProcessIdentity(process.Handle, 0, out identity, Marshal.SizeOf(typeof(INSTALL_PROCESS_IDENTITY)), out returnedLength);
            if (status != 0 || identity.Process.ToInt64() != process.Id || process.HasExited)
            {
                throw new InvalidOperationException("The retained installation process identity cannot be verified.");
            }
            return checked((int)identity.ParentProcess.ToInt64());
        }

        public static FileStream OpenAdmissionFile(string path)
        {
            SafeFileHandle handle = CreateFile(LauncherPaths.ToNativeFilesystemPath(path), 0xC0000000, 3, IntPtr.Zero, 4, 0x00200000, IntPtr.Zero);
            FileHandleInformation information;
            if (handle.IsInvalid || !GetFileInformationByHandle(handle, out information)
                || (information.Attributes & 0x410) != 0 || information.Links != 1)
            {
                int error = Marshal.GetLastWin32Error();
                handle.Dispose();
                throw new Win32Exception(error, "Installation admission must be a verified regular coordination file.");
            }
            try { return new FileStream(handle, FileAccess.ReadWrite); }
            catch { handle.Dispose(); throw; }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct INSTALL_PROCESS_IDENTITY
        {
            public IntPtr ExitStatus;
            public IntPtr Peb;
            public IntPtr Affinity;
            public IntPtr Priority;
            public IntPtr Process;
            public IntPtr ParentProcess;
        }

        [DllImport("ntdll.dll", EntryPoint = "NtQueryInformationProcess")]
        private static extern int QueryInstallProcessIdentity(IntPtr process, int informationClass, out INSTALL_PROCESS_IDENTITY information, int length, out int returnedLength);


        public static List<SafeFileHandle> RetainDirectoryAncestors(string path)
        {
            List<string> paths = new List<string>();
            string current = Path.GetFullPath(path);
            while (current != null)
            {
                paths.Add(current);
                if (string.Equals(current, Path.GetPathRoot(current), StringComparison.OrdinalIgnoreCase)) { break; }
                string parent = Path.GetDirectoryName(current.TrimEnd('\\'));
                if (string.Equals(parent, current, StringComparison.OrdinalIgnoreCase)) { break; }
                current = parent;
            }
            paths.Reverse();
            List<SafeFileHandle> handles = new List<SafeFileHandle>();
            try
            {
                foreach (string ancestor in paths)
                {
                    string nativeAncestor = LauncherPaths.ToNativeFilesystemPath(ancestor);
                    SafeFileHandle handle = CreateFile(nativeAncestor, 0x80, 3, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
                    handles.Add(handle);
                    FileHandleInformation information;
                    if (handle.IsInvalid || !GetFileInformationByHandle(handle, out information) || (information.Attributes & 0x410) != 0x10
                        || (GetFileAttributes(nativeAncestor) & 0x400) != 0)
                    {
                        throw new InvalidOperationException("An uninstall ancestor cannot be verified as a retained directory.");
                    }
                }
                return handles;
            }
            catch
            {
                foreach (SafeFileHandle handle in handles) { handle.Dispose(); }
                throw;
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SecurityAttributes
        {
            public int Length;
            public IntPtr Descriptor;
            public bool Inherit;
        }

        [DllImport("kernel32.dll", EntryPoint = "CreateDirectoryW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateSecuredDirectory(string path, ref SecurityAttributes attributes);

        [DllImport("kernel32.dll", EntryPoint = "CreateMutexW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateOwnershipMutex(ref SecurityAttributes attributes, bool initialOwner, string name);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);

        public static void WriteNewDurableFile(string path, string text)
        {
            byte[] bytes = new UTF8Encoding(false).GetBytes(text);
            using (FileStream stream = new FileStream(LauncherPaths.ToNativeFilesystemPath(path), FileMode.CreateNew, FileAccess.Write, FileShare.Read))
            {
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush(true);
            }
        }

        public static void CreateProtectedDirectory(string path, string security)
        {
            using (NativeSecurityDescriptor descriptor = new NativeSecurityDescriptor(security))
            {
                SecurityAttributes attributes = new SecurityAttributes();
                attributes.Length = Marshal.SizeOf(typeof(SecurityAttributes));
                attributes.Descriptor = descriptor.Handle;
                if (!CreateSecuredDirectory(LauncherPaths.ToNativeFilesystemPath(path), ref attributes))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Protected uninstall staging could not be created exclusively.");
                }
            }
        }

        public static Mutex AcquireSharedResourceGate()
        {
            const string name = "Global\\SoAI.SharedResourceOwnership.V1";
            using (NativeSecurityDescriptor descriptor = new NativeSecurityDescriptor("D:P(A;;GA;;;SY)(A;;GA;;;BA)"))
            {
                SecurityAttributes attributes = new SecurityAttributes();
                attributes.Length = Marshal.SizeOf(typeof(SecurityAttributes));
                attributes.Descriptor = descriptor.Handle;
                IntPtr native = CreateOwnershipMutex(ref attributes, false, name);
                if (native == IntPtr.Zero) { throw new Win32Exception(Marshal.GetLastWin32Error(), "Shared backend ownership coordination is unavailable."); }
                try
                {
                    Mutex gate = Mutex.OpenExisting(name);
                    try
                    {
                        try
                        {
                            if (!gate.WaitOne(TimeSpan.FromSeconds(150)))
                            {
                                throw new TimeoutException("Shared backend ownership is busy. Retry after the current installation operation completes.");
                            }
                        }
                        catch (AbandonedMutexException) { }
                        return gate;
                    }
                    catch { gate.Dispose(); throw; }
                }
                finally { CloseHandle(native); }
            }
        }

        public static void RemoveEmptySharedOwnership(string root, SafeFileHandle ownership)
        {
            string nativeRoot = LauncherPaths.ToNativeFilesystemPath(root);
            FileHandleInformation information;
            if (ownership.IsInvalid || !GetFileInformationByHandle(ownership, out information) || (information.Attributes & 0x410) != 0 || information.Links != 1)
            {
                throw new InvalidOperationException("Shared ownership coordination is not a verified regular file.");
            }
            foreach (string entry in Directory.GetFileSystemEntries(nativeRoot))
            {
                string name = Path.GetFileName(entry);
                if (name != "shared-resource-claims-v1.json" && name != "shared-resource-ownership-v1.lock")
                {
                    throw new InvalidOperationException("Shared ownership acquired an unrelated entry during final cleanup.");
                }
            }
            File.Delete(Path.Combine(nativeRoot, "shared-resource-claims-v1.json"));
            SetDeleteDisposition(ownership, "Empty shared ownership coordination could not be removed.");
        }

        public static void SetDeleteDisposition(SafeFileHandle handle, string failureMessage)
        {
            IntPtr disposition = Marshal.AllocHGlobal(1);
            try
            {
                Marshal.WriteByte(disposition, 1);
                if (!SetFileInformationByHandle(handle, 4, disposition, 1))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), failureMessage);
                }
            }
            finally { Marshal.FreeHGlobal(disposition); }
        }

        public static void ClearReadOnlyAttribute(SafeFileHandle handle, uint attributes, string failureMessage)
        {
            uint updated = attributes & ~0x1u;
            IntPtr information = Marshal.AllocHGlobal(40);
            try
            {
                for (int offset = 0; offset < 40; offset += 8) { Marshal.WriteInt64(information, offset, 0); }
                Marshal.WriteInt32(information, 32, unchecked((int)(updated == 0 ? 0x80u : updated)));
                if (!SetFileInformationByHandle(handle, 0, information, 40))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), failureMessage);
                }
            }
            finally { Marshal.FreeHGlobal(information); }
        }

        public static void ScheduleRemovalAtRestart(string path)
        {
            if (!MoveFileEx(LauncherPaths.ToNativeFilesystemPath(path), null, 0x4))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows did not accept removal at the next restart.");
            }
        }

        [DllImport("kernel32.dll", EntryPoint = "MoveFileExW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool MoveFileEx(string existingFileName, string newFileName, uint flags);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern SafeFileHandle CreateFile(string fileName, uint desiredAccess, uint shareMode, IntPtr securityAttributes, uint creationDisposition, uint flagsAndAttributes, IntPtr templateFile);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern bool CreateDirectory(string path, IntPtr securityAttributes);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern uint GetFileAttributes(string path);

        [StructLayout(LayoutKind.Sequential)]
        internal struct FileHandleInformation
        {
            public uint Attributes;
            public System.Runtime.InteropServices.ComTypes.FILETIME Created;
            public System.Runtime.InteropServices.ComTypes.FILETIME Accessed;
            public System.Runtime.InteropServices.ComTypes.FILETIME Modified;
            public uint VolumeSerial;
            public uint SizeHigh;
            public uint SizeLow;
            public uint Links;
            public uint IndexHigh;
            public uint IndexLow;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct LockRenameInformation
        {
            public byte ReplaceExisting;
            public IntPtr RootDirectory;
            public uint NameLength;
            public char Name;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        internal static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileHandleInformation information);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetFileInformationByHandle(SafeFileHandle handle, int informationClass, IntPtr information, uint size);

        public static string RecoverAbandonedInstallLock(string lockDirectory)
        {
            string nativeDirectory = LauncherPaths.ToNativeFilesystemPath(Path.GetFullPath(lockDirectory));
            if (!Directory.Exists(nativeDirectory) && GetFileAttributes(nativeDirectory) == uint.MaxValue)
            {
                int failure = Marshal.GetLastWin32Error();
                if (failure == 2 || failure == 3) { return null; }
                throw new Win32Exception(failure, "The installation lock cannot be inspected.");
            }
            using (Mutex gate = Mutex.OpenExisting("Global\\SoAI.WindowsInstaller.V1"))
            using (SafeFileHandle directory = CreateFile(nativeDirectory, 0x10080, 3, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero))
            {
                FileHandleInformation identity;
                if (directory.IsInvalid || !GetFileInformationByHandle(directory, out identity))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "The installation lock cannot be retained safely.");
                }
                if ((identity.Attributes & 0x410) != 0x10)
                {
                    throw new InvalidOperationException("The installation lock is not a regular retained directory.");
                }
                List<FileStream> evidence = new List<FileStream>();
                try
                {
                    foreach (string entry in Directory.GetFileSystemEntries(nativeDirectory))
                    {
                        string name = Path.GetFileName(entry);
                        if (name != "pid" && name != "token" && name != "owner-start-ms")
                        {
                            throw new InvalidOperationException("Unrecognized installation lock evidence requires repair and has been retained.");
                        }
                    }
                    string pidText = ReadLockEvidence(Path.Combine(nativeDirectory, "pid"), evidence);
                    string token = ReadLockEvidence(Path.Combine(nativeDirectory, "token"), evidence);
                    int ownerPid;
                    if (!int.TryParse(pidText, NumberStyles.None, CultureInfo.InvariantCulture, out ownerPid) || ownerPid <= 0
                        || !Regex.IsMatch(token, "\\A[0-9a-f]{64}\\z", RegexOptions.CultureInvariant))
                    {
                        throw new InvalidOperationException("Installation lock ownership is malformed and has been retained for repair.");
                    }
                    string startPath = Path.Combine(nativeDirectory, "owner-start-ms");
                    long? expectedStart = null;
                    uint startAttributes = GetFileAttributes(startPath);
                    if (startAttributes != uint.MaxValue)
                    {
                        long parsedStart;
                        if (!long.TryParse(ReadLockEvidence(startPath, evidence), NumberStyles.None, CultureInfo.InvariantCulture, out parsedStart) || parsedStart <= 0)
                        {
                            throw new InvalidOperationException("Installation lock process identity is malformed and has been retained.");
                        }
                        expectedStart = parsedStart;
                    }
                    else
                    {
                        int failure = Marshal.GetLastWin32Error();
                        if (failure != 2 && failure != 3) { throw new Win32Exception(failure, "Installation lock process identity cannot be inspected."); }
                    }
                    Process owner = null;
                    try { owner = Process.GetProcessById(ownerPid); }
                    catch (ArgumentException) { owner = null; }
                    if (owner != null)
                    {
                        using (owner)
                        {
                            if (!owner.HasExited)
                            {
                                double created = owner.StartTime.ToUniversalTime().ToFileTimeUtc() / 10000000.0 - 11644473600.0;
                                long started = (long)Math.Floor(created * 1000.0);
                                if (!expectedStart.HasValue || expectedStart.Value == started) { return null; }
                            }
                        }
                    }
                }
                finally
                {
                    foreach (FileStream stream in evidence) { stream.Dispose(); }
                }
                string retainedPath = Path.GetFullPath(lockDirectory) + ".abandoned-" + Guid.NewGuid().ToString("N");
                RenameRetainedLock(directory, LauncherPaths.ToNativeFilesystemPath(retainedPath));
                return retainedPath;
            }
        }

        private static string ReadLockEvidence(string path, List<FileStream> retained)
        {
            SafeFileHandle handle = CreateFile(path, 0x80000000, 1, IntPtr.Zero, 3, 0x00200000, IntPtr.Zero);
            FileHandleInformation information;
            if (handle.IsInvalid || !GetFileInformationByHandle(handle, out information))
            {
                int failure = Marshal.GetLastWin32Error();
                handle.Dispose();
                throw new Win32Exception(failure, "Installation lock ownership evidence cannot be retained.");
            }
            if ((information.Attributes & 0x410) != 0 || information.SizeHigh != 0 || information.SizeLow > 128)
            {
                handle.Dispose();
                throw new InvalidOperationException("Installation lock ownership evidence is not a bounded regular file.");
            }
            FileStream stream = new FileStream(handle, FileAccess.Read);
            retained.Add(stream);
            using (StreamReader reader = new StreamReader(stream, new UTF8Encoding(false, true), false, 128, true))
            {
                return reader.ReadToEnd().Trim();
            }
        }

        private static void RenameRetainedLock(SafeFileHandle handle, string destination)
        {
            byte[] name = Encoding.Unicode.GetBytes(destination);
            int nameOffset = Marshal.OffsetOf(typeof(LockRenameInformation), "Name").ToInt32();
            int size = checked(nameOffset + name.Length + sizeof(char));
            IntPtr information = Marshal.AllocHGlobal(size);
            try
            {
                Marshal.WriteInt32(information, 0);
                Marshal.WriteIntPtr(information, Marshal.OffsetOf(typeof(LockRenameInformation), "RootDirectory").ToInt32(), IntPtr.Zero);
                Marshal.WriteInt32(information, Marshal.OffsetOf(typeof(LockRenameInformation), "NameLength").ToInt32(), name.Length);
                Marshal.Copy(name, 0, IntPtr.Add(information, nameOffset), name.Length);
                Marshal.WriteInt16(information, nameOffset + name.Length, 0);
                if (!SetFileInformationByHandle(handle, 3, information, (uint)size))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Abandoned installation lock evidence could not be retained for recovery.");
                }
            }
            finally { Marshal.FreeHGlobal(information); }
        }
    }
}
