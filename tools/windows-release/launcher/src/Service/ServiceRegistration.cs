// SoAI Windows launcher ServiceRegistration [ServiceRegistration.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Threading;

namespace SoAILauncher
{
    public static class ServiceRegistration
    {
        public const string ServiceArgument = "--soai-backend-service";
        private const string RegisterArgument = "--soai-register-service";
        private const string UnregisterArgument = "--soai-unregister-service";
        private const string ServiceSecurity = "D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)(A;;CCLCSWLOCRRC;;;IU)(A;;CCLCSWLOCRRC;;;SU)(A;;RPLCLO;;;IU)";
        private const string LocalSystemAccount = "LocalSystem";
        private const string RepairMessage = "The SoAI background service is missing or damaged. Repair SoAI by running SoAI Setup again, or by reinstalling it from the complete archive.";
        private const uint SC_MANAGER_CONNECT = 0x0001;
        private const uint SC_MANAGER_CREATE_SERVICE = 0x0002;
        private const uint SERVICE_QUERY_CONFIG = 0x0001;
        private const uint SERVICE_CHANGE_CONFIG = 0x0002;
        private const uint SERVICE_QUERY_STATUS = 0x0004;
        private const uint SERVICE_START = 0x0010;
        private const uint SERVICE_STOP = 0x0020;
        private const uint DELETE = 0x00010000;
        private const uint READ_CONTROL = 0x00020000;
        private const uint WRITE_DAC = 0x00040000;
        private const uint SERVICE_WIN32_OWN_PROCESS = 0x00000010;
        private const uint SERVICE_DEMAND_START = 0x00000003;
        private const uint SERVICE_ERROR_NORMAL = 0x00000001;
        private const uint SERVICE_CONTROL_STOP = 0x00000001;
        private const uint SERVICE_STOPPED = 0x00000001;
        private const uint SERVICE_STOP_PENDING = 0x00000003;
        private const uint SERVICE_RUNNING = 0x00000004;
        private const uint SERVICE_CONFIG_DESCRIPTION = 1;
        private const uint SERVICE_CONFIG_FAILURE_ACTIONS = 2;
        private const uint DACL_SECURITY_INFORMATION = 0x00000004;
        private const int SC_STATUS_PROCESS_INFO = 0;
        private const int ERROR_INSUFFICIENT_BUFFER = 122;
        private const int ERROR_SERVICE_ALREADY_RUNNING = 1056;
        private const int ERROR_SERVICE_DISABLED = 1058;
        private const int ERROR_SERVICE_DOES_NOT_EXIST = 1060;
        private const uint ERROR_SERVICE_NEVER_STARTED = 1077;
        private const int ERROR_SERVICE_CANNOT_ACCEPT_CTRL = 1061;
        private const int ERROR_SERVICE_NOT_ACTIVE = 1062;
        private const int ERROR_SERVICE_MARKED_FOR_DELETE = 1072;
        private static readonly TimeSpan RegistrationStopTimeout = TimeSpan.FromMinutes(5);

        private static string StopDeadlineKey(string root)
        {
            return "Software\\SoAI.Lifecycle\\Stop\\" + LauncherPaths.StableRootIdentity(root);
        }

        internal static void PublishStopDeadline(LauncherPaths paths, double expires)
        {
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, ServiceName(paths.RootDirectory), SERVICE_QUERY_CONFIG | SERVICE_QUERY_STATUS))
            {
                if (service.IsInvalid)
                {
                    int failure = Marshal.GetLastWin32Error();
                    if (failure == ERROR_SERVICE_DOES_NOT_EXIST) { return; }
                    throw new Win32Exception(failure, "The SoAI service stop deadline could not be published.");
                }
                RequireRegisteredConfiguration(service, paths);
                SERVICE_STATUS_PROCESS status = QueryStatus(service);
                if (status.CurrentState == SERVICE_STOPPED) { return; }
                if (status.CurrentState == SERVICE_STOP_PENDING) { return; }
                using (Process process = Process.GetProcessById(status.ProcessId))
                {
                    if (!string.Equals(NativeBackendJob.ReadProcessImagePath(process.Handle), Path.Combine(paths.RootDirectory, "soai.exe"), StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException("The SoAI service process identity changed before its stop deadline could be published. Retry stop after verifying the service.");
                    }
                    long created = process.StartTime.ToUniversalTime().ToFileTimeUtc();
                    if (process.HasExited) { return; }
                    byte[] record = new byte[20];
                    Buffer.BlockCopy(BitConverter.GetBytes(expires), 0, record, 0, 8);
                    Buffer.BlockCopy(BitConverter.GetBytes(process.Id), 0, record, 8, 4);
                    Buffer.BlockCopy(BitConverter.GetBytes(created), 0, record, 12, 8);
                    using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                    using (RegistryKey publication = machine.CreateSubKey(StopDeadlineKey(paths.RootDirectory)))
                    {
                        publication.SetValue("CompletionDeadline", record, RegistryValueKind.Binary);
                        publication.Flush();
                    }
                }
            }
        }

        internal static TimeSpan ReadStopTimeout(string root, TimeSpan requested)
        {
            using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey publication = machine.OpenSubKey(StopDeadlineKey(root)))
            {
                if (publication == null) { return requested; }
                byte[] record = publication.GetValue("CompletionDeadline") as byte[];
                if (record == null || record.Length != 20) { throw new InvalidOperationException("The public stop deadline record is invalid."); }
                using (Process current = Process.GetCurrentProcess())
                {
                    if (BitConverter.ToInt32(record, 8) != current.Id
                        || BitConverter.ToInt64(record, 12) != current.StartTime.ToUniversalTime().ToFileTimeUtc()) { return requested; }
                }
                double expires = BitConverter.ToDouble(record, 0);
                double now = (double)Stopwatch.GetTimestamp() / Stopwatch.Frequency;
                if (double.IsNaN(expires) || double.IsInfinity(expires) || expires > now + 150)
                {
                    throw new InvalidOperationException("The public stop deadline record is invalid.");
                }
                return TimeSpan.FromSeconds(Math.Max(0, Math.Min(requested.TotalSeconds, expires - now)));
            }
        }

        internal static void ClearStopDeadline(string root, double? expectedDeadline)
        {
            Mutex ownership = null;
            try
            {
                if (!expectedDeadline.HasValue)
                {
                    bool created;
                    ownership = new Mutex(false, "Global\\SoAI.PublicStop." + LauncherPaths.StableRootIdentity(root), out created);
                    if (!created) { throw new InvalidOperationException("A public SoAI stop operation still owns this installation. Wait for its result before completing uninstall."); }
                }
                using (RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                {
                    bool empty;
                    using (RegistryKey publication = machine.OpenSubKey(StopDeadlineKey(root), true))
                    {
                        if (publication == null) { return; }
                        byte[] record = publication.GetValue("CompletionDeadline") as byte[];
                        if (expectedDeadline.HasValue && (record == null || record.Length != 20 || BitConverter.ToDouble(record, 0) != expectedDeadline.Value)) { return; }
                        publication.DeleteValue("CompletionDeadline", false);
                        publication.Flush();
                        empty = publication.SubKeyCount == 0 && publication.ValueCount == 0;
                    }
                    if (empty) { machine.DeleteSubKey(StopDeadlineKey(root), false); }
                }
            }
            finally { if (ownership != null) { ownership.Dispose(); } }
        }

        internal static bool IsCleanServiceStop(uint state, uint exitCode, uint serviceError)
        {
            return state == SERVICE_STOPPED && serviceError == 0
                && (exitCode == 0 || exitCode == ERROR_SERVICE_NEVER_STARTED);
        }

        internal static void RequireSuccessfulStop(string root)
        {
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, ServiceName(root), SERVICE_QUERY_STATUS))
            {
                if (service.IsInvalid)
                {
                    int failure = Marshal.GetLastWin32Error();
                    if (failure == ERROR_SERVICE_DOES_NOT_EXIST) { return; }
                    throw new Win32Exception(failure, "The SoAI service stop result could not be inspected.");
                }
                SERVICE_STATUS_PROCESS status = QueryStatus(service);
                if (!IsCleanServiceStop(status.CurrentState, status.Win32ExitCode, status.ServiceSpecificExitCode))
                {
                    throw new InvalidOperationException("The SoAI service did not verify clean shutdown. Its recovery evidence was retained; inspect soai-service.log before retrying.");
                }
            }
        }

        public static string ServiceName(string rootDirectory)
        {
            return "SoAI-" + LauncherPaths.StableRootIdentity(rootDirectory);
        }

        internal static string PipeName(LauncherPaths paths)
        {
            return "SoAI-Service-" + LauncherPaths.StableRootIdentity(paths.RootDirectory);
        }

        private static string DisplayName(LauncherPaths paths)
        {
            return "SoAI (" + LauncherPaths.StableRootIdentity(paths.RootDirectory) + ")";
        }

        private static string ImagePath(LauncherPaths paths)
        {
            return BackendProcess.Quote(Path.Combine(paths.RootDirectory, "soai.exe")) + " " + ServiceArgument;
        }

        public static bool IsCommand(string[] args)
        {
            return args != null && args.Length >= 1
                && (string.Equals(args[0], RegisterArgument, StringComparison.Ordinal)
                    || string.Equals(args[0], UnregisterArgument, StringComparison.Ordinal));
        }

        public static int Run(string[] args)
        {
            NativeConsole.UseStrictUtf8StandardStreams();
            try
            {
                if (args.Length != 2 || !LauncherPaths.IsAbsoluteFilesystemPath(args[1]))
                {
                    throw new ArgumentException("SoAI service registration requires one absolute installation directory.");
                }
                if (!PrivilegeState.IsElevated())
                {
                    throw new InvalidOperationException("SoAI service registration requires administrator access.");
                }
                if (string.Equals(args[0], RegisterArgument, StringComparison.Ordinal))
                {
                    Console.WriteLine(Register(args[1]) ? "created" : "updated");
                }
                else
                {
                    Console.WriteLine(Unregister(args[1]) ? "removed" : "absent");
                }
                return 0;
            }
            catch (Exception exception)
            {
                Console.Error.WriteLine("SoAI service registration failed: " + exception.Message);
                return 1;
            }
        }

        public static bool Register(string rootDirectory)
        {
            LauncherPaths paths = LauncherPaths.FromRoot(rootDirectory);
            string executable = Path.Combine(paths.RootDirectory, "soai.exe");
            if (!File.Exists(LauncherPaths.ToNativeFilesystemPath(executable)))
            {
                throw new FileNotFoundException("The SoAI launcher is missing from the installation directory.", executable);
            }
            string name = ServiceName(paths.RootDirectory);
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT | SC_MANAGER_CREATE_SERVICE))
            {
                bool created = false;
                ServiceHandle service = OpenServiceHandle(manager, name, SERVICE_CHANGE_CONFIG | SERVICE_QUERY_CONFIG | READ_CONTROL | WRITE_DAC);
                try
                {
                    if (service.IsInvalid)
                    {
                        int error = Marshal.GetLastWin32Error();
                        if (error != ERROR_SERVICE_DOES_NOT_EXIST)
                        {
                            throw new Win32Exception(error, "Windows could not open the SoAI service registration.");
                        }
                        service.Dispose();
                        service = CreateServiceHandle(
                            manager, name, DisplayName(paths), SERVICE_CHANGE_CONFIG | SERVICE_QUERY_CONFIG | READ_CONTROL | WRITE_DAC | DELETE,
                            SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START, SERVICE_ERROR_NORMAL, ImagePath(paths),
                            null, IntPtr.Zero, "\0", LocalSystemAccount, null);
                        if (service.IsInvalid)
                        {
                            int createError = Marshal.GetLastWin32Error();
                            throw new Win32Exception(createError, createError == ERROR_SERVICE_MARKED_FOR_DELETE
                                ? "A previous SoAI service is still being removed. Restart Windows, then run SoAI Setup again."
                                : "Windows could not create the SoAI service.");
                        }
                        created = true;
                    }
                    else if (!ChangeServiceConfig(
                        service, SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START, SERVICE_ERROR_NORMAL, ImagePath(paths),
                        null, IntPtr.Zero, "\0", LocalSystemAccount, string.Empty, DisplayName(paths)))
                    {
                        int changeError = Marshal.GetLastWin32Error();
                        throw new Win32Exception(changeError, changeError == ERROR_SERVICE_MARKED_FOR_DELETE
                            ? "A previous SoAI service is still being removed. Restart Windows, then run SoAI Setup again."
                            : "Windows could not update the SoAI service.");
                    }
                    ConfigureService(service, paths);
                    return created;
                }
                catch
                {
                    if (created)
                    {
                        DeleteService(service);
                    }
                    throw;
                }
                finally
                {
                    service.Dispose();
                }
            }
        }

        private static void ConfigureService(ServiceHandle service, LauncherPaths paths)
        {
            SERVICE_DESCRIPTION description = new SERVICE_DESCRIPTION();
            description.Description = "Runs the SoAI backend installed in " + paths.RootDirectory + ".";
            if (!ChangeServiceDescription(service, SERVICE_CONFIG_DESCRIPTION, ref description))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not describe the SoAI service.");
            }
            IntPtr action = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(SC_ACTION)));
            try
            {
                Marshal.StructureToPtr(new SC_ACTION(), action, false);
                SERVICE_FAILURE_ACTIONS failureActions = new SERVICE_FAILURE_ACTIONS();
                failureActions.Actions = action;
                if (!ChangeServiceFailureActions(service, SERVICE_CONFIG_FAILURE_ACTIONS, ref failureActions))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not clear the SoAI service recovery actions.");
                }
            }
            finally
            {
                Marshal.FreeHGlobal(action);
            }
            ApplyServiceSecurity(service, ServiceSecurity);
        }

        private static void ApplyServiceSecurity(ServiceHandle service, string security)
        {
            using (NativeSecurityDescriptor descriptor = new NativeSecurityDescriptor(security))
            {
                if (!SetServiceObjectSecurity(service, DACL_SECURITY_INFORMATION, descriptor.Handle))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not apply the SoAI service permissions.");
                }
            }
        }

        public static bool Unregister(string rootDirectory)
        {
            string name = ServiceName(LauncherPaths.FromRoot(rootDirectory).RootDirectory);
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, name, SERVICE_STOP | SERVICE_QUERY_STATUS | DELETE))
            {
                if (service.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error == ERROR_SERVICE_DOES_NOT_EXIST)
                    {
                        return false;
                    }
                    throw new Win32Exception(error, "Windows could not open the SoAI service registration.");
                }
                if (!StopAndWait(service, RegistrationStopTimeout))
                {
                    throw new TimeoutException("The SoAI service did not stop within 5 minutes.");
                }
                if (!DeleteService(service))
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error != ERROR_SERVICE_MARKED_FOR_DELETE)
                    {
                        throw new Win32Exception(error, "Windows could not remove the SoAI service.");
                    }
                }
                return true;
            }
        }

        public static bool Stop(string rootDirectory, int timeoutSeconds)
        {
            return Stop(rootDirectory, TimeSpan.FromSeconds(timeoutSeconds));
        }

        internal static bool Stop(string rootDirectory, TimeSpan timeout)
        {
            LauncherPaths paths = LauncherPaths.FromRoot(rootDirectory);
            string name = ServiceName(paths.RootDirectory);
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, name, SERVICE_STOP | SERVICE_QUERY_STATUS | SERVICE_QUERY_CONFIG))
            {
                if (service.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error == ERROR_SERVICE_DOES_NOT_EXIST)
                    {
                        return true;
                    }
                    throw new Win32Exception(error, "Windows could not open the SoAI service.");
                }
                RequireRegisteredConfiguration(service, paths);
                return StopAndWait(service, timeout);
            }
        }

        public static void Start(string rootDirectory)
        {
            string name = ServiceName(LauncherPaths.FromRoot(rootDirectory).RootDirectory);
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, name, SERVICE_START))
            {
                if (service.IsInvalid)
                {
                    throw new InvalidOperationException(RepairMessage, new Win32Exception(Marshal.GetLastWin32Error()));
                }
                if (!StartService(service, 0, IntPtr.Zero))
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error != ERROR_SERVICE_ALREADY_RUNNING)
                    {
                        throw new Win32Exception(error, "Windows could not start the SoAI background service.");
                    }
                }
            }
        }

        public static bool WaitForStopped(string rootDirectory, TimeSpan timeout)
        {
            string name = ServiceName(rootDirectory);
            Stopwatch elapsed = Stopwatch.StartNew();
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, name, SERVICE_QUERY_STATUS))
            {
                if (service.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error == ERROR_SERVICE_DOES_NOT_EXIST)
                    {
                        return true;
                    }
                    throw new Win32Exception(error, "Windows could not open the SoAI service.");
                }
                TimeSpan remaining = timeout > TimeSpan.Zero ? timeout - elapsed.Elapsed : TimeSpan.Zero;
                return StopAndWait(service, remaining, requestStop: false);
            }
        }

        internal static int EnsureRunning(LauncherPaths paths, ref bool startRequested)
        {
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, ServiceName(paths.RootDirectory), SERVICE_QUERY_CONFIG | SERVICE_QUERY_STATUS | SERVICE_START))
            {
                if (service.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    throw new InvalidOperationException(RepairMessage, new Win32Exception(error));
                }
                RequireRegisteredConfiguration(service, paths);
                SERVICE_STATUS_PROCESS status = QueryStatus(service);
                if (status.CurrentState == SERVICE_RUNNING)
                {
                    return status.ProcessId;
                }
                if (status.CurrentState != SERVICE_STOPPED)
                {
                    return 0;
                }
                if (startRequested && (status.Win32ExitCode != 0 || status.ServiceSpecificExitCode != 0))
                {
                    throw new InvalidOperationException("The SoAI background service stopped with error " + status.Win32ExitCode.ToString(CultureInfo.InvariantCulture) + ". Service diagnostics are in soai-service.log in the SoAI data\\logs folder.");
                }
                if (!StartService(service, 0, IntPtr.Zero))
                {
                    int error = Marshal.GetLastWin32Error();
                    if (error == ERROR_SERVICE_DISABLED)
                    {
                        throw new InvalidOperationException(RepairMessage, new Win32Exception(error));
                    }
                    if (error != ERROR_SERVICE_ALREADY_RUNNING)
                    {
                        throw new Win32Exception(error, "Windows could not start the SoAI background service.");
                    }
                }
                startRequested = true;
                return 0;
            }
        }

        internal static int QueryRunningProcessId(LauncherPaths paths)
        {
            using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT))
            using (ServiceHandle service = OpenServiceHandle(manager, ServiceName(paths.RootDirectory), SERVICE_QUERY_STATUS))
            {
                if (service.IsInvalid)
                {
                    throw new InvalidOperationException(RepairMessage, new Win32Exception(Marshal.GetLastWin32Error()));
                }
                SERVICE_STATUS_PROCESS status = QueryStatus(service);
                return status.CurrentState == SERVICE_RUNNING ? status.ProcessId : 0;
            }
        }

        private static void RequireRegisteredConfiguration(ServiceHandle service, LauncherPaths paths, string guest = null)
        {
            uint required;
            QueryServiceConfig(service, IntPtr.Zero, 0, out required);
            int error = Marshal.GetLastWin32Error();
            if (error != ERROR_INSUFFICIENT_BUFFER)
            {
                throw new Win32Exception(error, "Windows could not read the SoAI service configuration.");
            }
            IntPtr buffer = Marshal.AllocHGlobal((int)required);
            try
            {
                if (!QueryServiceConfig(service, buffer, required, out required))
                {
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not read the SoAI service configuration.");
                }
                QUERY_SERVICE_CONFIG configuration = (QUERY_SERVICE_CONFIG)Marshal.PtrToStructure(buffer, typeof(QUERY_SERVICE_CONFIG));
                bool matchesIdentity = guest != null
                    ? string.Equals(Marshal.PtrToStringUni(configuration.BinaryPathName), GuestImage(paths, guest), StringComparison.OrdinalIgnoreCase)
                        && string.Equals(Marshal.PtrToStringUni(configuration.ServiceStartName), WslDistribution.GuestAccount(paths, guest), StringComparison.OrdinalIgnoreCase)
                    : string.Equals(Marshal.PtrToStringUni(configuration.BinaryPathName), ImagePath(paths), StringComparison.OrdinalIgnoreCase)
                        && string.Equals(Marshal.PtrToStringUni(configuration.ServiceStartName), LocalSystemAccount, StringComparison.OrdinalIgnoreCase);
                if (configuration.ServiceType != SERVICE_WIN32_OWN_PROCESS
                    || configuration.StartType != SERVICE_DEMAND_START
                    || !matchesIdentity)
                {
                    throw new InvalidOperationException(RepairMessage);
                }
            }
            finally
            {
                Marshal.FreeHGlobal(buffer);
            }
        }

        private static bool StopAndWait(ServiceHandle service, TimeSpan timeout, bool requestStop = true)
        {
            Stopwatch elapsed = Stopwatch.StartNew();
            bool stopRequested = false;
            while (true)
            {
                SERVICE_STATUS_PROCESS status = QueryStatus(service);
                if (status.CurrentState == SERVICE_STOPPED)
                {
                    return true;
                }
                if (requestStop && !stopRequested && status.CurrentState != SERVICE_STOP_PENDING)
                {
                    SERVICE_STATUS ignored;
                    if (ControlService(service, SERVICE_CONTROL_STOP, out ignored))
                    {
                        stopRequested = true;
                    }
                    else
                    {
                        int error = Marshal.GetLastWin32Error();
                        if (error != ERROR_SERVICE_CANNOT_ACCEPT_CTRL && error != ERROR_SERVICE_NOT_ACTIVE)
                        {
                            throw new Win32Exception(error, "Windows could not stop the SoAI service.");
                        }
                    }
                }
                if (elapsed.Elapsed >= timeout)
                {
                    return false;
                }
                Thread.Sleep(250);
            }
        }

        private const int BootstrapVerificationSeconds = 120;
        private const string GuestArgument = "--soai-wsl-service";
        private const string GuestSecurity = "D:P(A;;GA;;;SY)(A;;GA;;;BA)";

        private static string GuestImage(LauncherPaths paths, string plugin)
        {
            return BackendProcess.Quote(Path.Combine(paths.RootDirectory, "soai.exe")) + " " + GuestArgument + " " + plugin;
        }

        private sealed class GuestService : System.ServiceProcess.ServiceBase
        {
            private readonly WslDistribution distribution;
            private WslInference inference;

            protected override void OnStop()
            {
                if (inference != null)
                {
                    RequestAdditionalTime(55000);
                    using (inference) { ExitCode = inference.Shutdown(); }
                }
            }

            internal GuestService(LauncherPaths paths, string plugin)
            {
                distribution = new WslDistribution(paths, plugin);
                ServiceName = WslDistribution.GuestName(paths, plugin);
                AutoLog = false;
                using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                {
                    IdentityReference expected = new NTAccount(WslDistribution.GuestAccount(paths, plugin)).Translate(typeof(SecurityIdentifier));
                    if (!expected.Equals(identity.User) || new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                    {
                        throw new UnauthorizedAccessException();
                    }
                }
            }

            protected override void OnStart(string[] arguments)
            {
                try
                {
                    if (arguments.Length == 0)
                    {
                        RequestAdditionalTime(60000);
                        WslDistribution.CheckAvailability();
                    }
                    else if (arguments.Length == 2 && (arguments[0] == WslDistribution.Provision || arguments[0] == WslDistribution.InspectImport)
                        && WslDistribution.ValidDigest(arguments[1]))
                    {
                        RequestAdditionalTime(1500000);
                        if (arguments[0] == WslDistribution.InspectImport) { distribution.InspectDestination(arguments[1]); }
                        else { distribution.Reconcile(false, arguments[1]); }
                    }
                    else if (arguments.Length == 2 && arguments[0] == WslDistribution.BootstrapCommand
                        && WslDistribution.ValidDigest(arguments[1]))
                    {
                        RequestAdditionalTime((WslDistribution.BootstrapSeconds + BootstrapVerificationSeconds) * 1000);
                        distribution.Bootstrap(arguments[1]);
                    }
                    else if (arguments.Length == 8 && arguments[0] == WslInference.Command)
                    {
                        RequestAdditionalTime(90000);
                        inference = new WslInference(arguments[1]);
                        try { inference.Start(distribution, arguments, Stop); }
                        catch
                        {
                            inference.Dispose();
                            throw;
                        }
                    }
                    else if (arguments.Length == 1 && arguments[0] == WslDistribution.Idle)
                    {
                        RequestAdditionalTime(135000);
                        distribution.RequireIdle();
                    }
                    else if (arguments.Length == 1 && arguments[0] == WslDistribution.Retire)
                    {
                        RequestAdditionalTime(540000);
                        distribution.Reconcile(true, null);
                        WslPlatform.RequireEmptyGuestInventory();
                    }
                    else
                    {
                        throw new ArgumentException("Unexpected WSL service arguments.");
                    }
                }
                catch (Win32Exception error)
                {
                    ExitCode = error.NativeErrorCode == 0 ? 1 : error.NativeErrorCode;
                    throw;
                }
            }
        }

        internal static bool IsGuestCommand(string[] arguments)
        {
            return arguments.Length > 0 && (arguments[0] == GuestArgument || arguments[0] == "--soai-wsl-check"
                || arguments[0] == WslDistribution.RemoveService || WslPlatform.IsOperation(arguments[0]) || arguments[0] == WslDistribution.Provision
                || arguments[0] == WslInference.Command || arguments[0] == WslDistribution.Idle
                || arguments[0] == WslDistribution.Retire || arguments[0] == WslDistribution.BootstrapCommand);
        }

        internal static int RunGuestCommand(LauncherPaths paths, string[] arguments, bool uninstall = false)
        {
            if (arguments.Length != 2 || !IsGuestCommand(arguments) || !WslDistribution.ValidGuestPlugin(arguments[1])
                || (uninstall && arguments[0] != WslDistribution.Retire && arguments[0] != WslDistribution.RemoveService))
            {
                return 87;
            }
            string plugin = arguments[1];
            try
            {
                if (arguments[0] == GuestArgument)
                {
                    using (GuestService guest = new GuestService(paths, plugin))
                    {
                        System.ServiceProcess.ServiceBase.Run(guest);
                    }
                    return 0;
                }
                using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
                {
                    if (!(uninstall ? PrivilegeState.IsElevated() : identity.IsSystem)
                        || !InstallationSecurity.IsSecured(paths.RootDirectory))
                    {
                        return 5;
                    }
                }
                using (ServiceHandle manager = OpenManager(SC_MANAGER_CONNECT | SC_MANAGER_CREATE_SERVICE))
                using (ServiceHandle backend = OpenServiceHandle(manager, ServiceName(paths.RootDirectory), SERVICE_QUERY_CONFIG))
                {
                    if (backend.IsInvalid)
                    {
                        return Marshal.GetLastWin32Error();
                    }
                    RequireRegisteredConfiguration(backend, paths);
                    if (WslPlatform.IsOperation(arguments[0]))
                    {
                        return WslPlatform.Service(paths, plugin, arguments[0]);
                    }
                    uint access = SERVICE_QUERY_CONFIG | SERVICE_QUERY_STATUS | SERVICE_STOP | SERVICE_START | WRITE_DAC | DELETE;
                    using (var models = new WslModelAccess(paths, plugin))
                    using (ServiceHandle existing = OpenServiceHandle(manager, WslDistribution.GuestName(paths, plugin), access))
                    {
                        int error = existing.IsInvalid ? Marshal.GetLastWin32Error() : 0;
                        if (!existing.IsInvalid)
                        {
                            RequireRegisteredConfiguration(existing, paths, plugin);
                            if (!SettleUnattendedGuest(QueryStatus(existing).CurrentState,
                                () => StopAndWait(existing, TimeSpan.FromSeconds(60))))
                            {
                                return ERROR_SERVICE_ALREADY_RUNNING;
                            }
                        }
                        else if (error != ERROR_SERVICE_DOES_NOT_EXIST)
                        {
                            return error;
                        }
                        models.Recover();
                        WslDistribution distribution = new WslDistribution(paths, plugin);
                        if (WslPlatform.ResumeProfileRetirement(paths, distribution, !existing.IsInvalid, arguments[0])) { return 0; }
                        if (arguments[0] == WslDistribution.RemoveService)
                        {
                            distribution.FinishRetirement();
                            return existing.IsInvalid || DeleteService(existing) ? 0 : Marshal.GetLastWin32Error();
                        }
                        if (!existing.IsInvalid) { return RunGuest(existing, paths, distribution, arguments[0], models); }
                        if (arguments[0] == WslInference.Command || arguments[0] == WslDistribution.Idle) { return error; }
                        if (arguments[0] == WslDistribution.Retire && !distribution.HasRuntimeStorage())
                        {
                            return 0;
                        }
                        string name = WslDistribution.GuestName(paths, plugin);
                        using (ServiceHandle created = CreateServiceHandle(manager, name, name, access,
                            SERVICE_WIN32_OWN_PROCESS, SERVICE_DEMAND_START, SERVICE_ERROR_NORMAL, GuestImage(paths, plugin),
                            null, IntPtr.Zero, null, WslDistribution.GuestAccount(paths, plugin), null))
                        {
                            if (created.IsInvalid)
                            {
                                return Marshal.GetLastWin32Error();
                            }
                            int result = 1;
                            try
                            {
                                RequireRegisteredConfiguration(created, paths, plugin);
                                result = RunGuest(created, paths, distribution, arguments[0], models);
                                return result;
                            }
                            finally
                            {
                                if (result != 0 && result != WslDistribution.ArchiveRequired && !WslPlatform.HasGuestProfile(paths, plugin))
                                {
                                    distribution.RequireReleasedStorage();
                                    if (!DeleteService(created)) { throw new Win32Exception(Marshal.GetLastWin32Error()); }
                                }
                            }
                        }
                    }
                }
            }
            catch (Win32Exception error)
            {
                return error.NativeErrorCode == 0 ? 1 : error.NativeErrorCode;
            }
            catch (Exception error)
            {
                Console.Error.WriteLine("SoAI WSL service failed ({0}).", error.GetType().Name);
                return 1;
            }
        }

        internal static bool SettleUnattendedGuest(uint state, Func<bool> stopAndWait)
        {
            return state == SERVICE_STOPPED || ((state == SERVICE_RUNNING || state == SERVICE_STOP_PENDING) && stopAndWait());
        }

        private static int RunGuest(ServiceHandle service, LauncherPaths paths, WslDistribution distribution, string operation, WslModelAccess models)
        {
            ApplyServiceSecurity(service, GuestSecurity);
            string instance = Guid.NewGuid().ToString("N");
            string account = WslDistribution.GuestAccount(paths, distribution.Plugin);
            using (var control = operation == WslInference.Command ? WslInference.OpenControl(account, instance) : null)
            {
                byte[] options = null;
                string[] request = new string[0];
                int timeout = 75;
                if (operation == WslInference.Command)
                {
                    request = WslInference.Request(instance, WslDistribution.ApprovedDigest(paths), models, distribution, out options);
                    timeout = 105;
                }
                else if (operation == WslDistribution.Idle || operation == WslDistribution.Retire)
                {
                    request = new string[] { operation };
                    timeout = operation == WslDistribution.Idle ? 150 : 555;
                }
                else if (operation == WslDistribution.BootstrapCommand)
                {
                    request = new string[] { operation, WslDistribution.ApprovedDigest(paths) };
                    timeout = WslDistribution.BootstrapSeconds + BootstrapVerificationSeconds + 15;
                }
                if (operation != "--soai-wsl-check")
                {
                    bool provision = operation == WslDistribution.Provision;
                    if (provision) { request = new string[] { operation, WslDistribution.ApprovedDigest(paths) }; }
                    else if (operation != WslInference.Command) { distribution.VerifyReceipt(); }
                    distribution.PrepareStorage(account, provision || operation == WslDistribution.Retire);
                    if (provision && distribution.NeedsArchive(request[1])) { request[0] = WslDistribution.InspectImport; }
                    else if (provision) { timeout = 1515; }
                }
                if (!StartGuestService(service, (uint)request.Length, request)) { return Marshal.GetLastWin32Error(); }
                int? inferenceResult = null;
                Stopwatch elapsed = Stopwatch.StartNew();
                try
                {
                    while (elapsed.Elapsed < TimeSpan.FromSeconds(timeout))
                    {
                        SERVICE_STATUS_PROCESS status = QueryStatus(service);
                        if (status.CurrentState == SERVICE_RUNNING)
                        {
                            if (operation == WslDistribution.Provision && request[0] == WslDistribution.InspectImport) { return WslDistribution.ArchiveRequired; }
                            if (operation == WslDistribution.Retire) { WslPlatform.RecordProfileRetirement(paths, distribution.Plugin); }
                            if (control == null) { return 0; }
                            inferenceResult = WslInference.WaitForServer(control, status.ProcessId, options, request, models, distribution);
                            break;
                        }
                        if (status.CurrentState == SERVICE_STOPPED)
                        {
                            return status.Win32ExitCode == 0 ? 1 : unchecked((int)status.Win32ExitCode);
                        }
                        Thread.Sleep(250);
                    }
                    if (!inferenceResult.HasValue) { throw new TimeoutException("The SoAI WSL service did not start."); }
                }
                finally
                {
                    if (!StopAndWait(service, TimeSpan.FromSeconds(60)))
                    {
                        throw new TimeoutException("The SoAI WSL service did not stop.");
                    }
                }
                if (inferenceResult.Value != 1) { return inferenceResult.Value; }
                SERVICE_STATUS_PROCESS terminal = QueryStatus(service);
                return terminal.CurrentState == SERVICE_STOPPED
                    ? WslInference.ShutdownStatus(unchecked((int)terminal.Win32ExitCode), false) : 1;
            }
        }

        private static ServiceHandle OpenManager(uint access)
        {
            ServiceHandle manager = OpenSCManager(null, null, access);
            if (manager.IsInvalid)
            {
                int error = Marshal.GetLastWin32Error();
                manager.Dispose();
                throw new Win32Exception(error, "Windows could not open the service manager.");
            }
            return manager;
        }

        private static SERVICE_STATUS_PROCESS QueryStatus(ServiceHandle service)
        {
            SERVICE_STATUS_PROCESS status;
            int returned;
            if (!QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO, out status, Marshal.SizeOf(typeof(SERVICE_STATUS_PROCESS)), out returned))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows could not read the SoAI service state.");
            }
            return status;
        }

        private sealed class ServiceHandle : SafeHandleZeroOrMinusOneIsInvalid
        {
            private ServiceHandle()
                : base(true)
            {
            }

            protected override bool ReleaseHandle()
            {
                return CloseServiceHandle(handle);
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SERVICE_STATUS
        {
            public uint ServiceType;
            public uint CurrentState;
            public uint ControlsAccepted;
            public uint Win32ExitCode;
            public uint ServiceSpecificExitCode;
            public uint CheckPoint;
            public uint WaitHint;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SERVICE_STATUS_PROCESS
        {
            public uint ServiceType;
            public uint CurrentState;
            public uint ControlsAccepted;
            public uint Win32ExitCode;
            public uint ServiceSpecificExitCode;
            public uint CheckPoint;
            public uint WaitHint;
            public int ProcessId;
            public uint ServiceFlags;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct QUERY_SERVICE_CONFIG
        {
            public uint ServiceType;
            public uint StartType;
            public uint ErrorControl;
            public IntPtr BinaryPathName;
            public IntPtr LoadOrderGroup;
            public uint TagId;
            public IntPtr Dependencies;
            public IntPtr ServiceStartName;
            public IntPtr DisplayName;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct SERVICE_DESCRIPTION
        {
            public string Description;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SC_ACTION
        {
            public int Type;
            public uint Delay;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct SERVICE_FAILURE_ACTIONS
        {
            public uint ResetPeriod;
            public string RebootMessage;
            public string Command;
            public uint ActionCount;
            public IntPtr Actions;
        }

        [DllImport("advapi32.dll", EntryPoint = "OpenSCManagerW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern ServiceHandle OpenSCManager(string machineName, string databaseName, uint desiredAccess);

        [DllImport("advapi32.dll", EntryPoint = "OpenServiceW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern ServiceHandle OpenServiceHandle(ServiceHandle manager, string serviceName, uint desiredAccess);

        [DllImport("advapi32.dll", EntryPoint = "CreateServiceW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern ServiceHandle CreateServiceHandle(ServiceHandle manager, string serviceName, string displayName, uint desiredAccess, uint serviceType, uint startType, uint errorControl, string binaryPathName, string loadOrderGroup, IntPtr tagId, string dependencies, string serviceStartName, string password);

        [DllImport("advapi32.dll", EntryPoint = "ChangeServiceConfigW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool ChangeServiceConfig(ServiceHandle service, uint serviceType, uint startType, uint errorControl, string binaryPathName, string loadOrderGroup, IntPtr tagId, string dependencies, string serviceStartName, string password, string displayName);

        [DllImport("advapi32.dll", EntryPoint = "ChangeServiceConfig2W", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool ChangeServiceDescription(ServiceHandle service, uint infoLevel, ref SERVICE_DESCRIPTION information);

        [DllImport("advapi32.dll", EntryPoint = "ChangeServiceConfig2W", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool ChangeServiceFailureActions(ServiceHandle service, uint infoLevel, ref SERVICE_FAILURE_ACTIONS information);

        [DllImport("advapi32.dll", EntryPoint = "QueryServiceConfigW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool QueryServiceConfig(ServiceHandle service, IntPtr configuration, uint bufferSize, out uint bytesNeeded);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool QueryServiceStatusEx(ServiceHandle service, int infoLevel, out SERVICE_STATUS_PROCESS status, int bufferSize, out int bytesNeeded);

        [DllImport("advapi32.dll", EntryPoint = "StartServiceW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool StartService(ServiceHandle service, uint argumentCount, IntPtr arguments);

        [DllImport("advapi32.dll", EntryPoint = "StartServiceW", CharSet = CharSet.Unicode, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool StartGuestService(ServiceHandle service, uint count,
            [MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr, SizeParamIndex = 1)] string[] arguments);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool ControlService(ServiceHandle service, uint control, out SERVICE_STATUS status);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool DeleteService(ServiceHandle service);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetServiceObjectSecurity(ServiceHandle service, uint securityInformation, IntPtr securityDescriptor);

        [DllImport("advapi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool CloseServiceHandle(IntPtr handle);
    }
}
