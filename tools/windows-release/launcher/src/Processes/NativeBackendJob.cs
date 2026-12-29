// SoAI Windows launcher NativeBackendJob [NativeBackendJob.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace SoAILauncher
{
    public sealed class NativeBackendJob : IDisposable
    {
        public static string ReadProcessImagePath(IntPtr process)
        {
            StringBuilder image = new StringBuilder(32768);
            int length = image.Capacity;
            if (!QueryFullProcessImageName(process, 0, image, ref length))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "The retained Windows process image could not be verified.");
            }
            return LauncherPaths.RemoveWindowsPathNamespace(image.ToString());
        }

        private const uint CREATE_SUSPENDED = 0x00000004;
        private const uint CREATE_NO_WINDOW = 0x08000000;
        private const uint GENERIC_READ = 0x80000000;
        private const uint FILE_SHARE_READ = 0x00000001;
        private const uint FILE_SHARE_WRITE = 0x00000002;
        private const uint OPEN_EXISTING = 3;
        private const uint STARTF_USESHOWWINDOW = 0x00000001;
        private const uint STARTF_USESTDHANDLES = 0x00000100;
        private const uint HANDLE_FLAG_INHERIT = 0x00000001;
        private const uint JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800;
        private const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000;
        private const int JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9;
        private const int JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1;
        private const uint WAIT_TIMEOUT = 258;
        private const int SYSTEM_EXTENDED_HANDLE_INFORMATION = 64;
        private const uint STATUS_INFO_LENGTH_MISMATCH = 0xC0000004;
        private const uint PROCESS_DUP_HANDLE = 0x00000040;
        private const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000;
        private const uint DUPLICATE_SAME_ACCESS = 0x00000002;
        private readonly Process process;
        private readonly bool allowBreakaway;
        private IntPtr jobHandle;
        private bool committed;

        private NativeBackendJob(Process process, IntPtr jobHandle, bool allowBreakaway)
        {
            this.process = process;
            this.allowBreakaway = allowBreakaway;
            this.jobHandle = jobHandle;
        }

        public bool HasExited { get { return process.HasExited; } }
        public int ExitCode { get { return process.ExitCode; } }
        public Process ProcessHandle { get { return process; } }

        internal static NativeBackendJob StartServiceStop(LauncherPaths paths, TimeSpan remaining)
        {
            double expires = (double)Stopwatch.GetTimestamp() / Stopwatch.Frequency + Math.Max(0, remaining.TotalSeconds);
            string python = ResolveProcessPath(paths.ResolveStopPythonExecutable(), preserveExecutableNamespace: true);
            BackendProcess.RequireBackendMain(paths);
            BackendProcess.ConfigureBackendEnvironment(paths);
            string script = "import logging,os,sys\n"
                + "from app.cli.instance_control import handle_stop\n"
                + "from app.cli.windows_lifecycle_request import verify_stopped_instance\n"
                + "os.environ['SOAI_WINDOWS_STOP_DEADLINE_SECONDS']=sys.argv[2]\n"
                + "logging.basicConfig(level=logging.INFO)\n"
                + "logger=logging.getLogger('launcher.service_stop')\n"
                + "sys.exit(0 if verify_stopped_instance(sys.argv[1],logger,expected_edition='soai-core') else handle_stop(sys.argv[1],logger,expected_edition='soai-core'))";
            return StartProcess(python, "-P -c " + BackendProcess.Quote(script) + " " + BackendProcess.Quote(paths.RootDirectory)
                + " " + BackendProcess.Quote(expires.ToString("R", CultureInfo.InvariantCulture)), paths.RootDirectory,
                Path.Combine(paths.RootDirectory, "data", "logs", "soai-launcher.log"), false);
        }

        internal static NativeBackendJob Start(LauncherPaths paths, string[] args)
        {
            string python = ResolveProcessPath(LauncherCommand.IsStopCommand(args) ? paths.ResolveStopPythonExecutable() : BackendProcess.ResolvePython(paths, args), preserveExecutableNamespace: true);
            BackendProcess.RequireBackendMain(paths);
            BackendProcess.ConfigureBackendEnvironment(paths);
            return StartProcess(
                python,
                BackendProcess.Quote(paths.BackendMain) + BackendProcess.BuildArgumentString(args),
                paths.RootDirectory,
                Path.Combine(paths.RootDirectory, "data", "logs", "soai-launcher.log"));
        }

        [DllImport("kernel32.dll", EntryPoint = "GetStdHandle", SetLastError = true)]
        private static extern IntPtr GetConsoleStandardHandle(int stream);

        public void Commit()
        {
            SetKillOnJobClose(jobHandle, false, allowBreakaway);
            committed = true;
        }

        internal void CancelControl()
        {
            if (jobHandle == IntPtr.Zero) { return; }
            try
            {
                if (!TerminateJobObject(jobHandle, 1))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "The owned stop control could not be cancelled.");
                }
            }
            finally
            {
                CloseHandle(jobHandle);
                jobHandle = IntPtr.Zero;
                process.Dispose();
            }
        }

        public bool HasActiveProcesses()
        {
            return CountActiveProcesses(jobHandle) > 0;
        }

        public static NativeBackendJob StartProcess(string executable, string arguments, string workingDirectory, string logPath)
        {
            return StartProcess(executable, arguments, workingDirectory, logPath, true);
        }

        internal static NativeBackendJob StartProcess(string executable, string arguments, string workingDirectory, string logPath, bool allowBreakaway)
        {
            STARTUPINFO startupInfo = CreateStartupInfo();
            string logDirectory = Path.GetDirectoryName(Path.GetFullPath(logPath));
            Directory.CreateDirectory(logDirectory);
            using (SafeFileHandle input = OpenNullInput())
            using (FileStream output = new FileStream(logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
            {
                startupInfo.hStdInput = input.DangerousGetHandle();
                startupInfo.hStdOutput = output.SafeFileHandle.DangerousGetHandle();
                startupInfo.hStdError = startupInfo.hStdOutput;
                return StartProcessWithStreams(executable, arguments, workingDirectory, startupInfo, false, allowBreakaway);
            }
        }

        internal static NativeBackendJob StartConsoleProcess(string executable, string arguments, string workingDirectory)
        {
            STARTUPINFO startupInfo = CreateStartupInfo();
            startupInfo.hStdInput = GetConsoleStandardHandle(-10);
            startupInfo.hStdOutput = GetConsoleStandardHandle(-11);
            startupInfo.hStdError = GetConsoleStandardHandle(-12);
            return StartProcessWithStreams(executable, arguments, workingDirectory, startupInfo, true, false);
        }

        public static int ReleaseInheritedKillOnCloseJobs(string rootDirectory)
        {
            IntPtr currentProcess = GetCurrentProcess();
            bool inJob;
            if (!IsProcessInJob(currentProcess, IntPtr.Zero, out inJob))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows job membership could not be inspected.");
            }
            if (!inJob)
            {
                return 0;
            }
            string launcherPath = Path.Combine(Path.GetFullPath(rootDirectory), "soai.exe");
            int currentProcessId;
            using (Process current = Process.GetCurrentProcess())
            {
                currentProcessId = current.Id;
            }
            IntPtr probe = CreateJobObject(IntPtr.Zero, null);
            if (probe == IntPtr.Zero)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows job ownership could not be inspected.");
            }
            int released = 0;
            try
            {
                byte[] table = QuerySystemHandleTable();
                int pointerSize = IntPtr.Size;
                int entrySize = 3 * pointerSize + 16;
                long count = ReadPointerSized(table, 0);
                if (count < 0 || 2L * pointerSize + count * entrySize > table.Length)
                {
                    throw new InvalidOperationException("Windows job ownership could not be inspected.");
                }
                int jobType = -1;
                for (long index = 0; index < count; index++)
                {
                    int offset = checked((int)(2 * pointerSize + index * entrySize));
                    if (ReadPointerSized(table, offset + pointerSize) == currentProcessId && ReadPointerSized(table, offset + 2 * pointerSize) == probe.ToInt64())
                    {
                        jobType = BitConverter.ToUInt16(table, offset + 3 * pointerSize + 6);
                        break;
                    }
                }
                if (jobType < 0)
                {
                    throw new InvalidOperationException("Windows job ownership could not be inspected.");
                }
                Dictionary<long, IntPtr> launcherOwners = new Dictionary<long, IntPtr>();
                try
                {
                    for (long index = 0; index < count; index++)
                    {
                        int offset = checked((int)(2 * pointerSize + index * entrySize));
                        if (BitConverter.ToUInt16(table, offset + 3 * pointerSize + 6) != jobType)
                        {
                            continue;
                        }
                        long ownerId = ReadPointerSized(table, offset + pointerSize);
                        if (ownerId == currentProcessId)
                        {
                            continue;
                        }
                        IntPtr owner;
                        if (!launcherOwners.TryGetValue(ownerId, out owner))
                        {
                            owner = OpenLauncherOwner(ownerId, launcherPath);
                            launcherOwners[ownerId] = owner;
                        }
                        if (owner == IntPtr.Zero)
                        {
                            continue;
                        }
                        IntPtr job;
                        if (!DuplicateHandle(owner, new IntPtr(ReadPointerSized(table, offset + 2 * pointerSize)), currentProcess, out job, 0, false, DUPLICATE_SAME_ACCESS))
                        {
                            continue;
                        }
                        try
                        {
                            bool member;
                            if (!IsProcessInJob(currentProcess, job, out member) || !member)
                            {
                                continue;
                            }
                            JOBOBJECT_EXTENDED_LIMIT_INFORMATION information;
                            int informationLength = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
                            if (!QueryInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, out information, informationLength, IntPtr.Zero))
                            {
                                throw new Win32Exception(Marshal.GetLastWin32Error(), "The previous launcher job could not be inspected.");
                            }
                            if ((information.BasicLimitInformation.LimitFlags & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) == 0)
                            {
                                continue;
                            }
                            information.BasicLimitInformation.LimitFlags &= ~JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                            if (!SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ref information, informationLength))
                            {
                                throw new Win32Exception(Marshal.GetLastWin32Error(), "The previous launcher job could not release this maintenance.");
                            }
                            released++;
                        }
                        finally
                        {
                            CloseHandle(job);
                        }
                    }
                }
                finally
                {
                    foreach (IntPtr owner in launcherOwners.Values)
                    {
                        if (owner != IntPtr.Zero)
                        {
                            CloseHandle(owner);
                        }
                    }
                }
            }
            finally
            {
                CloseHandle(probe);
            }
            return released;
        }

        private static IntPtr OpenLauncherOwner(long processId, string launcherPath)
        {
            IntPtr owner = OpenProcess(PROCESS_DUP_HANDLE | PROCESS_QUERY_LIMITED_INFORMATION, false, unchecked((uint)processId));
            if (owner == IntPtr.Zero)
            {
                return IntPtr.Zero;
            }
            StringBuilder image = new StringBuilder(32768);
            int imageLength = image.Capacity;
            if (QueryFullProcessImageName(owner, 0, image, ref imageLength))
            {
                string imagePath = image.ToString(0, imageLength);
                if (imagePath.StartsWith(@"\\?\", StringComparison.Ordinal))
                {
                    imagePath = imagePath.Substring(4);
                }
                if (string.Equals(imagePath, launcherPath, StringComparison.OrdinalIgnoreCase))
                {
                    return owner;
                }
            }
            CloseHandle(owner);
            return IntPtr.Zero;
        }

        private static byte[] QuerySystemHandleTable()
        {
            int length = 1 << 20;
            while (true)
            {
                IntPtr buffer = Marshal.AllocHGlobal(length);
                try
                {
                    int required;
                    uint status = NtQuerySystemInformation(SYSTEM_EXTENDED_HANDLE_INFORMATION, buffer, length, out required);
                    if (status == STATUS_INFO_LENGTH_MISMATCH)
                    {
                        if (length >= (1 << 29))
                        {
                            throw new InvalidOperationException("Windows job ownership could not be inspected.");
                        }
                        length = Math.Max(length * 2, required + (1 << 16));
                        continue;
                    }
                    if (status != 0)
                    {
                        throw new InvalidOperationException("Windows job ownership could not be inspected (NTSTATUS 0x" + status.ToString("X8", CultureInfo.InvariantCulture) + ").");
                    }
                    byte[] table = new byte[length];
                    Marshal.Copy(buffer, table, 0, length);
                    return table;
                }
                finally
                {
                    Marshal.FreeHGlobal(buffer);
                }
            }
        }

        private static long ReadPointerSized(byte[] table, int offset)
        {
            return IntPtr.Size == 8 ? BitConverter.ToInt64(table, offset) : BitConverter.ToUInt32(table, offset);
        }

        public static void PrepareTemporaryEnvironment()
        {
            Dictionary<string, string> resolved = new Dictionary<string, string>();
            foreach (string name in new string[] { "TEMP", "TMP", "TMPDIR" })
            {
                string value = Environment.GetEnvironmentVariable(name);
                if (!string.IsNullOrEmpty(value))
                {
                    resolved.Add(name, ResolveEnvironmentValue(name, value));
                }
            }
            foreach (KeyValuePair<string, string> entry in resolved)
            {
                Environment.SetEnvironmentVariable(entry.Key, entry.Value);
            }
        }

        private static string ResolveEnvironmentValue(string name, string value)
        {
            if (!string.IsNullOrEmpty(value)
                && (string.Equals(name, "TEMP", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(name, "TMP", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(name, "TMPDIR", StringComparison.OrdinalIgnoreCase)))
            {
                return ResolveProcessPath(value, true);
            }
            return value;
        }

        public static NativeBackendJob StartLoggedProcess(ProcessStartInfo startInfo, string stdoutLogPath, string stderrLogPath)
        {
            if (startInfo == null || startInfo.UseShellExecute || startInfo.RedirectStandardInput)
            {
                throw new ArgumentException("Logged native commands require direct execution with inherited null input.");
            }
            string executableName = Path.GetFileName(startInfo.FileName);
            bool preservePythonNamespace = Path.IsPathRooted(startInfo.FileName)
                && (string.Equals(executableName, "python.exe", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(executableName, "pythonw.exe", StringComparison.OrdinalIgnoreCase));
            string executable = ResolveProcessPath(startInfo.FileName, preserveExecutableNamespace: preservePythonNamespace);
            string workingDirectory = ResolveProcessPath(startInfo.WorkingDirectory, true);
            List<string> names = new List<string>();
            foreach (string name in startInfo.EnvironmentVariables.Keys) { names.Add(name); }
            names.Sort(StringComparer.OrdinalIgnoreCase);
            StringBuilder environmentText = new StringBuilder();
            foreach (string name in names)
            {
                string value = startInfo.EnvironmentVariables[name];
                if (value == null) { continue; }
                if (name.Length == 0 || name.IndexOf('\0') >= 0 || value.IndexOf('\0') >= 0
                    || (name.IndexOf('=') >= 0 && !(name.Length == 3 && name[0] == '=' && name[2] == ':')))
                {
                    throw new ArgumentException("A native command environment entry is invalid.");
                }
                value = ResolveEnvironmentValue(name, value);
                environmentText.Append(name).Append('=').Append(value).Append('\0');
            }
            environmentText.Append('\0');
            IntPtr environment = Marshal.StringToHGlobalUni(environmentText.ToString());
            try
            {
                STARTUPINFO startupInfo = CreateStartupInfo();
                using (SafeFileHandle input = OpenNullInput())
                using (FileStream output = new FileStream(stdoutLogPath, FileMode.CreateNew, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
                using (FileStream error = new FileStream(stderrLogPath, FileMode.CreateNew, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
                {
                    startupInfo.hStdInput = input.DangerousGetHandle();
                    startupInfo.hStdOutput = output.SafeFileHandle.DangerousGetHandle();
                    startupInfo.hStdError = error.SafeFileHandle.DangerousGetHandle();
                    return StartProcessWithStreams(executable, startInfo.Arguments, workingDirectory, startupInfo, false, false, environment);
                }
            }
            finally { Marshal.FreeHGlobal(environment); }
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint GetShortPathName(string longPath, StringBuilder shortPath, uint bufferLength);

        public static string ResolveProcessPath(string path, bool isWorkingDirectory = false, bool preserveExecutableNamespace = false)
        {
            if (string.IsNullOrEmpty(path)) { return path; }
            string logical = LauncherPaths.RemoveWindowsPathNamespace(path);
            if (preserveExecutableNamespace && (isWorkingDirectory || !LauncherPaths.IsAbsoluteFilesystemPath(logical)))
            {
                throw new ArgumentException("Native executable paths must be absolute and cannot be working directories.");
            }
            int prefixLength = preserveExecutableNamespace ? (logical.StartsWith("\\\\", StringComparison.Ordinal) ? 6 : 4) : 0;
            int maximumLength = (!isWorkingDirectory || logical.EndsWith("\\", StringComparison.Ordinal) ? 259 : 258) - prefixLength;
            if (logical.Length <= maximumLength) { return preserveExecutableNamespace ? LauncherPaths.ToNativeFilesystemPath(logical, preservePhysicalName: true) : logical; }
            StringBuilder buffer = new StringBuilder(32768);
            uint length = GetShortPathName(LauncherPaths.ToNativeFilesystemPath(logical), buffer, (uint)buffer.Capacity);
            if (length == 0)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not resolve a short physical process path. Use an installation path supported by the host's filesystem and process APIs.");
            }
            string result = buffer.ToString();
            result = LauncherPaths.RemoveWindowsPathNamespace(result);
            prefixLength = preserveExecutableNamespace ? (result.StartsWith("\\\\", StringComparison.Ordinal) ? 6 : 4) : 0;
            maximumLength = (!isWorkingDirectory || result.EndsWith("\\", StringComparison.Ordinal) ? 259 : 258) - prefixLength;
            if (length >= buffer.Capacity || result.Length > maximumLength)
            {
                throw new InvalidOperationException("This long process path has no usable existing short filesystem name. Choose a shorter installation path; SoAI does not change the host's short-name policy.");
            }
            return preserveExecutableNamespace ? LauncherPaths.ToNativeFilesystemPath(result, preservePhysicalName: true) : result;
        }
        private static STARTUPINFO CreateStartupInfo()
        {
            STARTUPINFO startupInfo = new STARTUPINFO();
            startupInfo.cb = Marshal.SizeOf(typeof(STARTUPINFO));
            startupInfo.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES;
            startupInfo.wShowWindow = 0;
            return startupInfo;
        }

        private static NativeBackendJob StartProcessWithStreams(string executable, string arguments, string workingDirectory, STARTUPINFO startupInfo, bool useConsole, bool allowBreakaway, IntPtr environment = default(IntPtr))
        {
            if (Path.IsPathRooted(executable) && executable.Length >= 260)
            {
                executable = LauncherPaths.ToNativeFilesystemPath(executable);
            }
            workingDirectory = NativeBackendJob.ResolveProcessPath(workingDirectory, true);
            RequireInheritableHandle(startupInfo.hStdInput);
            RequireInheritableHandle(startupInfo.hStdOutput);
            RequireInheritableHandle(startupInfo.hStdError);
            PROCESS_INFORMATION processInfo;
            StringBuilder commandLine = new StringBuilder(BackendProcess.Quote(executable) + " " + arguments);
            uint creationFlags = CREATE_SUSPENDED | CREATE_NO_WINDOW;
            if (useConsole) { creationFlags = CREATE_SUSPENDED; }
            if (environment != IntPtr.Zero) { creationFlags |= 0x00000400; }
            if (!CreateProcess(executable, commandLine, IntPtr.Zero, IntPtr.Zero, true, creationFlags, environment, workingDirectory, ref startupInfo, out processInfo))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to create the administrator backend process.");
            }
            IntPtr job = IntPtr.Zero;
            Process process = null;
            try
            {
                job = CreateJobObject(IntPtr.Zero, null);
                if (job == IntPtr.Zero)
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to create the backend rollback job.");
                }
                SetKillOnJobClose(job, true, allowBreakaway);
                if (!AssignProcessToJobObject(job, processInfo.hProcess))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to assign the backend process to its rollback job.");
                }
                process = Process.GetProcessById(processInfo.dwProcessId);
                if (WaitForSingleObject(process.Handle, 0) != WAIT_TIMEOUT)
                {
                    throw new InvalidOperationException("The suspended process exited before its lifetime could be retained.");
                }
                if (ResumeThread(processInfo.hThread) == UInt32.MaxValue)
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to resume the backend process.");
                }
                CloseHandle(processInfo.hThread);
                CloseHandle(processInfo.hProcess);
                return new NativeBackendJob(process, job, allowBreakaway);
            }
            catch (Exception startupFailure)
            {
                if (process != null)
                {
                    process.Dispose();
                }
                List<Exception> failures = new List<Exception> { startupFailure };
                try
                {
                    StopIncompleteProcess(processInfo.hProcess, "incomplete backend startup");
                }
                catch (Exception cleanupFailure)
                {
                    failures.Add(cleanupFailure);
                }
                finally
                {
                    CloseHandle(processInfo.hThread);
                    CloseHandle(processInfo.hProcess);
                }
                if (job != IntPtr.Zero)
                {
                    try
                    {
                        TerminateAndWaitForJob(job);
                    }
                    catch (Exception cleanupFailure)
                    {
                        failures.Add(cleanupFailure);
                    }
                    finally
                    {
                        CloseHandle(job);
                    }
                }
                if (failures.Count > 1)
                {
                    throw new AggregateException("Backend startup and process cleanup failed.", failures);
                }
                throw;
            }
        }

        internal static void StopIncompleteProcess(IntPtr process, string subject)
        {
            if (!TerminateProcess(process, 1))
            {
                int error = Marshal.GetLastWin32Error();
                if (WaitForSingleObject(process, 0) != 0)
                {
                    throw new Win32Exception(error, "Failed to stop the " + subject + ".");
                }
            }
            if (WaitForSingleObject(process, 10000) != 0)
            {
                throw new TimeoutException("The " + subject + " did not exit; recovery requires repair.");
            }
        }

        private static void RequireInheritableHandle(IntPtr handle)
        {
            if (!SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to prepare hidden backend output handles.");
            }
        }

        private static SafeFileHandle OpenNullInput()
        {
            SafeFileHandle handle = NativeFilesystemHandles.CreateFile("NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, IntPtr.Zero, OPEN_EXISTING, 0, IntPtr.Zero);
            if (handle.IsInvalid)
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to open the hidden backend input device.");
            }
            return handle;
        }

        internal sealed class CleanupUnverifiedException : IOException
        {
            internal readonly NativeBackendJob JobOwner;
            internal IDisposable InstallationOwner;
            internal CleanupUnverifiedException(NativeBackendJob owner, Exception cause)
                : base("The owned Windows process tree did not verify cleanup. Installation ownership and recovery evidence are retained.", cause)
            { JobOwner = owner; }
        }

        public void Dispose()
        {
            if (jobHandle == IntPtr.Zero) { return; }
            try
            {
                if (!committed) { TerminateAndWaitForJob(jobHandle); }
                process.Dispose();
                if (!CloseHandle(jobHandle))
                { throw new Win32Exception(Marshal.GetLastWin32Error(), "The verified Windows job handle could not be released."); }
                jobHandle = IntPtr.Zero;
            }
            catch (Exception exception)
            { throw new CleanupUnverifiedException(this, exception); }
        }

        private static void TerminateAndWaitForJob(IntPtr job)
        {
            if (!TerminateJobObject(job, 1))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to stop the owned backend job; recovery requires repair.");
            }
            Stopwatch deadline = Stopwatch.StartNew();
            do
            {
                if (CountActiveProcesses(job) == 0)
                {
                    return;
                }
                Thread.Sleep(25);
            }
            while (deadline.Elapsed < TimeSpan.FromSeconds(10));
            throw new TimeoutException("Backend descendants remain active; recovery requires repair.");
        }

        private static uint CountActiveProcesses(IntPtr job)
        {
            JOBOBJECT_BASIC_ACCOUNTING_INFORMATION information;
            if (!QueryInformationJobObject(job, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, out information, Marshal.SizeOf(typeof(JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)), IntPtr.Zero))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to verify backend job exit; recovery requires repair.");
            }
            return information.ActiveProcesses;
        }

        private static void SetKillOnJobClose(IntPtr job, bool enabled, bool allowBreakaway)
        {
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION information = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
            information.BasicLimitInformation.LimitFlags = (allowBreakaway ? JOB_OBJECT_LIMIT_BREAKAWAY_OK : 0) | (enabled ? JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE : 0);
            int informationLength = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
            if (!SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ref information, informationLength))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Failed to configure the backend rollback job.");
            }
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
        private struct PROCESS_INFORMATION
        {
            public IntPtr hProcess;
            public IntPtr hThread;
            public int dwProcessId;
            public int dwThreadId;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
        {
            public long PerProcessUserTimeLimit;
            public long PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize;
            public UIntPtr MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass;
            public uint SchedulingClass;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct IO_COUNTERS
        {
            public ulong ReadOperationCount;
            public ulong WriteOperationCount;
            public ulong OtherOperationCount;
            public ulong ReadTransferCount;
            public ulong WriteTransferCount;
            public ulong OtherTransferCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        {
            public long TotalUserTime;
            public long TotalKernelTime;
            public long ThisPeriodTotalUserTime;
            public long ThisPeriodTotalKernelTime;
            public uint TotalPageFaultCount;
            public uint TotalProcesses;
            public uint ActiveProcesses;
            public uint TotalTerminatedProcesses;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        {
            public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
            public IO_COUNTERS IoInfo;
            public UIntPtr ProcessMemoryLimit;
            public UIntPtr JobMemoryLimit;
            public UIntPtr PeakProcessMemoryUsed;
            public UIntPtr PeakJobMemoryUsed;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateProcess(string applicationName, StringBuilder commandLine, IntPtr processAttributes, IntPtr threadAttributes, bool inheritHandles, uint creationFlags, IntPtr environment, string currentDirectory, ref STARTUPINFO startupInfo, out PROCESS_INFORMATION processInformation);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr jobAttributes, string name);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool TerminateJobObject(IntPtr job, uint exitCode);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool QueryInformationJobObject(IntPtr job, int informationClass, out JOBOBJECT_BASIC_ACCOUNTING_INFORMATION information, int informationLength, IntPtr returnLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr job, int informationClass, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION information, int informationLength);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint ResumeThread(IntPtr thread);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool TerminateProcess(IntPtr process, uint exitCode);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetHandleInformation(IntPtr handle, uint mask, uint flags);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool QueryInformationJobObject(IntPtr job, int informationClass, out JOBOBJECT_EXTENDED_LIMIT_INFORMATION information, int informationLength, IntPtr returnLength);

        [DllImport("kernel32.dll")]
        internal static extern IntPtr GetCurrentProcess();

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint desiredAccess, bool inheritHandle, uint processId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool DuplicateHandle(IntPtr sourceProcess, IntPtr sourceHandle, IntPtr targetProcess, out IntPtr targetHandle, uint desiredAccess, bool inheritHandle, uint options);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool QueryFullProcessImageName(IntPtr process, uint flags, StringBuilder imageName, ref int size);

        [DllImport("ntdll.dll")]
        private static extern uint NtQuerySystemInformation(int informationClass, IntPtr information, int informationLength, out int returnLength);
    }
}
