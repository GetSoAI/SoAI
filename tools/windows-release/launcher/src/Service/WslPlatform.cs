// SoAI Windows WSL platform servicing [WslPlatform.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32;
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal static class WslPlatform
    {
        internal const string EnableArgument = "--soai-wsl-enable-platform";
        internal const string VerifyArgument = "--soai-wsl-verify-platform";
        internal const string InstallArgument = "--soai-wsl-install-runtime";
        [DllImport("userenv.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool DeleteProfile(string sid, string path, string computer);

        internal const string GuestDisk = "ext4.vhdx";
        private const int DistributionInstalled = 1;

        internal static bool IsInstalledGuest(RegistryKey registration)
        {
            const RegistryValueOptions raw = RegistryValueOptions.DoNotExpandEnvironmentNames;
            return object.Equals(registration.GetValue("State"), DistributionInstalled)
                && object.Equals(registration.GetValue("VhdFileName", GuestDisk, raw), GuestDisk)
                && object.Equals(registration.GetValue("PackageFamilyName", "", raw), "");
        }

        private const int OperationCancelled = 1223;

        internal static string QuoteArgument(string argument)
        {
            return Regex.IsMatch(argument, @"\A[A-Za-z0-9_-]+\z") ? argument : BackendProcess.Quote(argument);
        }

        private static string BootstrapLease(string path)
        {
            try { return WslDistribution.RequireEntry(path, false); }
            catch (Win32Exception error)
            {
                if (error.NativeErrorCode == 2 || error.NativeErrorCode == 3) { return null; }
                throw;
            }
        }

        internal static void RunBootstrap(ProcessStartInfo start, int seconds, string root, Action terminate)
        {
            string lease = Path.Combine(root, "bootstrap.active");
            string identity = BootstrapLease(lease);
            SuperviseBootstrap(start, TimeSpan.FromSeconds(seconds),
                () => identity != null && BootstrapLease(lease) == identity, terminate);
        }

        internal static int GuestFailureDetail(StreamReader errors)
        {
            char[] buffer = new char[4096];
            string tail = string.Empty;
            int count;
            int failure = 0;
            while ((count = errors.Read(buffer, 0, buffer.Length)) != 0)
            {
                tail += new string(buffer, 0, count);
                Match detail = Regex.Match(tail, @"^SOAI-FAILURE (200[23][0-9A-F]{4})\r?\n",
                    RegexOptions.Multiline | RegexOptions.RightToLeft);
                if (detail.Success) { failure = Convert.ToInt32(detail.Groups[1].Value, 16); }
                if (tail.Length > 8192) { tail = tail.Substring(tail.Length - 8192); }
            }
            if (failure != 0) { return failure; }
            Match frame = Regex.Match(tail, @"^  File ""<string>"", line ([1-9][0-9]{0,3})(?:,|\r?$)",
                RegexOptions.Multiline | RegexOptions.RightToLeft);
            return frame.Success ? 0x20010000 + int.Parse(frame.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture) : 0;
        }

        internal static int GuestExitCode(int status, Task<int> failureDetail)
        {
            if (!failureDetail.Wait(10000)) { throw new System.TimeoutException("Guest diagnostics did not close."); }
            return status == 1 && failureDetail.Result != 0 ? failureDetail.Result : status;
        }

        internal static void SuperviseBootstrap(ProcessStartInfo start, TimeSpan timeout,
            Func<bool> admitted, Action terminate)
        {
            if (!admitted()) { throw new Win32Exception(OperationCancelled); }
            Stopwatch elapsed = Stopwatch.StartNew();
            start.RedirectStandardError = true;
            using (Process client = Process.Start(start))
            {
                Task<int> failureDetail = Task.Run(() => GuestFailureDetail(client.StandardError));
                try
                {
                    while (!client.WaitForExit(1000))
                    {
                        if (elapsed.Elapsed >= timeout) { throw new System.TimeoutException("Guest installation expired."); }
                        if (!admitted()) { throw new Win32Exception(OperationCancelled); }
                    }
                    int status = GuestExitCode(client.ExitCode, failureDetail);
                    if (status != 0) { throw new Win32Exception(status); }
                }
                finally
                {
                    if (!client.HasExited)
                    {
                        try { terminate(); }
                        finally
                        {
                            if (!client.WaitForExit(10000))
                            {
                                client.Kill();
                                if (!client.WaitForExit(10000)) { throw new System.TimeoutException("WSL client did not stop."); }
                                throw new InvalidOperationException("Guest installation shutdown was not confirmed.");
                            }
                        }
                    }
                }
            }
        }

        internal static void RequireEmptyGuestInventory()
        {
            using (RegistryKey catalog = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Lxss"))
            {
                if (catalog != null && catalog.SubKeyCount != 0)
                {
                    throw new InvalidOperationException("The guest profile still has WSL registrations.");
                }
            }
        }

        private static string ProfileJournal(LauncherPaths paths, string plugin)
        {
            string path = Path.Combine(paths.RootDirectory, "data", "state", "wsl-" + plugin + "-profile-retirement");
            InitialUserProvisioningCommand.RequireTrustedAncestors(path);
            return path;
        }

        private static string ProfileDirectory(LauncherPaths paths, string plugin)
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),
                "ServiceProfiles", WslDistribution.GuestName(paths, plugin));
        }

        private static string RegisteredProfile(string sid)
        {
            using (RegistryKey profile = Registry.LocalMachine.OpenSubKey(
                @"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\" + sid))
            {
                if (profile == null) { return null; }
                string path = profile.GetValue("ProfileImagePath") as string;
                if (string.IsNullOrEmpty(path)) { throw new InvalidDataException("Invalid guest profile registration."); }
                return path;
            }
        }

        private static string ProfileSid(string account)
        {
            return new NTAccount(account).Translate(typeof(SecurityIdentifier)).Value;
        }

        internal static bool HasGuestProfile(LauncherPaths paths, string plugin)
        {
            return InitialUserProvisioningCommand.Exists(ProfileDirectory(paths, plugin))
                || RegisteredProfile(ProfileSid(WslDistribution.GuestAccount(paths, plugin))) != null;
        }

        private const string DirectoryIdentity = @"\A[0-9a-f]{24}\z";

        internal static string ProfileEvidence(string sid, string expected, string registered, string identity)
        {
            if (!Regex.IsMatch(sid, @"\AS-1-5-80(-[0-9]{1,10}){5}\z")
                || string.IsNullOrEmpty(expected)
                || !string.Equals(expected, registered, StringComparison.OrdinalIgnoreCase)
                || !Regex.IsMatch(identity, DirectoryIdentity))
            {
                throw new InvalidDataException("Unexpected WSL service profile.");
            }
            return sid + "|" + identity;
        }

        private static string ObserveProfile(string sid, string directory)
        {
            InitialUserProvisioningCommand.RequireTrustedAncestors(Path.GetDirectoryName(directory));
            string registered = RegisteredProfile(sid);
            if (registered == null && !InitialUserProvisioningCommand.Exists(directory)) { return null; }
            return ProfileEvidence(sid, directory, registered, WslDistribution.RequireEntry(directory, true));
        }

        internal static void RecordProfileRetirement(LauncherPaths paths, string plugin)
        {
            string sid = ProfileSid(WslDistribution.GuestAccount(paths, plugin));
            string evidence = ObserveProfile(sid, ProfileDirectory(paths, plugin));
            if (evidence != null) { NativeFilesystemHandles.WriteNewDurableFile(ProfileJournal(paths, plugin), evidence); }
        }

        internal static bool ProfileRetirementPending(LauncherPaths paths, string plugin)
        {
            return InitialUserProvisioningCommand.Exists(ProfileJournal(paths, plugin));
        }

        internal static bool ShouldDeleteProfile(string sid, string evidence, string observed)
        {
            if (!evidence.StartsWith(sid + "|", StringComparison.Ordinal)
                || !Regex.IsMatch(evidence.Substring(sid.Length + 1), DirectoryIdentity)
                || (observed != null && observed != evidence))
            {
                throw new InvalidDataException("WSL retirement identity changed.");
            }
            return observed != null;
        }

        internal static bool ResumeProfileRetirement(LauncherPaths paths, WslDistribution distribution,
            bool registered, string operation)
        {
            string plugin = distribution.Plugin;
            string account = WslDistribution.GuestAccount(paths, plugin);
            string journal = ProfileJournal(paths, plugin);
            if (!InitialUserProvisioningCommand.Exists(journal))
            {
                if (registered && operation == WslDistribution.RemoveService && HasGuestProfile(paths, plugin))
                {
                    throw new InvalidOperationException("Retire the guest before removing its profile.");
                }
                return false;
            }
            if (!registered || (operation != WslDistribution.Retire && operation != WslDistribution.RemoveService))
            {
                throw new InvalidOperationException("Finish pending WSL profile removal first.");
            }
            distribution.RequireReleasedStorage();
            string record = WslDistribution.RequireEntry(journal, false);
            string native = LauncherPaths.ToNativeFilesystemPath(journal);
            if (new FileInfo(native).Length > 256) { throw new InvalidDataException("Invalid guest retirement record."); }
            string evidence = File.ReadAllText(native);
            string sid = ProfileSid(account);
            string directory = ProfileDirectory(paths, plugin);
            if (operation == WslDistribution.Retire) { return true; }
            Stopwatch elapsed = Stopwatch.StartNew();
            while (true)
            {
                using (RegistryKey hive = Registry.Users.OpenSubKey(sid))
                {
                    if (hive == null) { break; }
                }
                if (elapsed.Elapsed >= TimeSpan.FromSeconds(30))
                {
                    throw new Win32Exception(RebootRequired, "Windows still holds the guest profile. Restart Windows and retry removal.");
                }
                Thread.Sleep(500);
            }
            string observed = ObserveProfile(sid, directory);
            if (ShouldDeleteProfile(sid, evidence, observed))
            {
                if (!DeleteProfile(sid, directory, null)) { throw new Win32Exception(Marshal.GetLastWin32Error()); }
            }
            if (ObserveProfile(sid, directory) != null || WslDistribution.RequireEntry(journal, false) != record)
            {
                throw new InvalidOperationException("Guest profile cleanup was not confirmed.");
            }
            File.Delete(native);
            return false;
        }

        private const int InstallerRequired = 0x20000001;
        private const int VirtualizationUnavailable = 0x20000002;
        private const uint SecondLevelAddressTranslation = 20;
        private const uint FirmwareVirtualization = 21;
        internal const int RebootRequired = 3010;
        private const int InvalidData = 13;
        private const int ServiceDisabled = 1058;
        private const int ServiceMissing = 1060;
        private const int ServicingBusy = 1618;
        private const string Feature = "VirtualMachinePlatform";

        internal static bool IsOperation(string operation)
        {
            return operation == EnableArgument || operation == VerifyArgument || operation == InstallArgument;
        }

        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern bool IsProcessorFeaturePresent(uint feature);

        internal static int CheckVirtualization(bool translation, bool firmware, Func<Tuple<int, string>> hypervisor)
        {
            if (translation && firmware) { return 0; }
            Tuple<int, string> observation = hypervisor();
            if (observation.Item1 != 0) { return InvalidData; }
            switch (observation.Item2.Trim())
            {
                case "True": return 0;
                case "False": return VirtualizationUnavailable;
                default: return InvalidData;
            }
        }

        private static Tuple<int, string> QueryHypervisor()
        {
            string executable = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
            const string query = "(Get-CimInstance -ClassName Win32_ComputerSystem -Property HypervisorPresent -ErrorAction Stop).HypervisorPresent";
            return RunPlatformCommand(new ProcessStartInfo(executable,
                "-NoProfile -NonInteractive -Command " + BackendProcess.Quote(query)), 15000);
        }

        internal static int Service(LauncherPaths paths, string plugin, string operation)
        {
            int capability = CheckVirtualization(IsProcessorFeaturePresent(SecondLevelAddressTranslation),
                IsProcessorFeaturePresent(FirmwareVirtualization), QueryHypervisor);
            if (capability != 0) { return capability; }
            return Ensure(operation != VerifyArgument, RunDism, delegate
            {
                int runtime = RuntimeStatus();
                if (runtime != ServiceMissing || operation == VerifyArgument) { return runtime; }
                string digest = WslDistribution.ApprovedDigest(paths, "wsl_sha256");
                string installer = new WslDistribution(paths, plugin).InstallerPath();
                if (operation != InstallArgument) { return InstallerRequired; }
                return InstallRuntime(installer, digest);
            });
        }

        internal static int RuntimeStartStatus(object value)
        {
            if (!(value is int)) { return InvalidData; }
            switch ((ServiceStartMode)(int)value)
            {
                case ServiceStartMode.Automatic:
                case ServiceStartMode.Manual: return 0;
                case ServiceStartMode.Disabled: return ServiceDisabled;
                default: return InvalidData;
            }
        }

        private static int RuntimeStatus()
        {
            using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\WslService"))
            {
                return key == null ? ServiceMissing : RuntimeStartStatus(key.GetValue("Start"));
            }
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct TrustFile
        {
            internal uint Size;
            internal string Path;
            internal IntPtr Handle;
            internal IntPtr Subject;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct TrustData
        {
            internal uint Size;
            internal IntPtr Policy;
            internal IntPtr Client;
            internal uint UserInterface;
            internal uint Revocation;
            internal uint SubjectType;
            internal IntPtr Subject;
            internal uint Action;
            internal IntPtr State;
            internal IntPtr Reference;
            internal uint Flags;
            internal uint Context;
            internal IntPtr Signature;
        }

        [DllImport("wintrust.dll", ExactSpelling = true)]
        private static extern int WinVerifyTrust(IntPtr window, ref Guid action, ref TrustData data);

        private static int VerifySignature(string installer, FileStream input)
        {
            Guid policy = new Guid("00AAC56B-CD44-11D0-8CC2-00C04FC295EE");
            TrustFile file = new TrustFile {
                Size = (uint)Marshal.SizeOf(typeof(TrustFile)), Path = installer,
                Handle = input.SafeFileHandle.DangerousGetHandle()
            };
            TrustData data = new TrustData {
                Size = (uint)Marshal.SizeOf(typeof(TrustData)), UserInterface = 2,
                SubjectType = 1, Subject = Marshal.AllocHGlobal((int)file.Size), Flags = 0x1000
            };
            try
            {
                Marshal.StructureToPtr(file, data.Subject, false);
                try { return WinVerifyTrust(new IntPtr(-1), ref policy, ref data); }
                finally { Marshal.DestroyStructure(data.Subject, typeof(TrustFile)); }
            }
            finally
            {
                Marshal.FreeHGlobal(data.Subject);
                GC.KeepAlive(input);
            }
        }

        private static int InstallRuntime(string installer, string digest)
        {
            using (FileStream input = File.Open(installer, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (WslDistribution.Digest(input) != digest) { throw new InvalidDataException("Unexpected WSL installer content."); }
                input.Position = 0;
                int trust = VerifySignature(installer, input);
                if (trust != 0) { return trust; }
                int current = RuntimeStatus();
                if (current != ServiceMissing) { return current; }
                ProcessStartInfo start = new ProcessStartInfo(
                    Path.Combine(Environment.SystemDirectory, "msiexec.exe"),
                    "/i " + BackendProcess.Quote(installer) + " /qn /norestart");
                start.WorkingDirectory = Environment.SystemDirectory;
                start.UseShellExecute = false;
                start.CreateNoWindow = true;
                using (Process process = Process.Start(start))
                {
                    if (!process.WaitForExit(900000))
                    {
                        process.Kill();
                        if (!process.WaitForExit(10000)) { throw new System.TimeoutException("WSL installation did not stop."); }
                        return 1460;
                    }
                    return ReconcileInstallerExit(process.ExitCode, RuntimeStatus);
                }
            }
        }

        internal static int ReconcileInstallerExit(int exitCode, Func<int> runtimeStatus)
        {
            if (exitCode != 0 && exitCode != RebootRequired) { return exitCode; }
            int installed = runtimeStatus();
            if (installed == ServiceMissing && exitCode == RebootRequired) { return RebootRequired; }
            return installed == 0 ? exitCode : installed;
        }

        internal static int Ensure(bool enable, Func<bool, Tuple<int, string>> service, Func<int> runtime)
        {
            Tuple<int, string> inventory = service(false);
            if (inventory.Item1 != 0)
            {
                return inventory.Item1;
            }
            int state = ReadState(inventory.Item2);
            if (state != 0 && (!enable || (state != ServiceDisabled && state != RebootRequired)))
            {
                return state;
            }
            int installation = runtime();
            if (installation != 0 && installation != RebootRequired) { return installation; }
            if (state == RebootRequired) { return RebootRequired; }
            if (state == 0) { return installation; }
            Tuple<int, string> result = service(true);
            if (result.Item1 != 0)
            {
                return result.Item1;
            }
            inventory = service(false);
            int observed = inventory.Item1 == 0 ? ReadState(inventory.Item2) : inventory.Item1;
            return observed == 0 ? installation : observed;
        }

        private static int ReadState(string output)
        {
            string name = null;
            string state = null;
            using (StringReader reader = new StringReader(output))
            {
                string line;
                while ((line = reader.ReadLine()) != null)
                {
                    int separator = line.IndexOf(':');
                    if (separator < 0)
                    {
                        continue;
                    }
                    string field = line.Substring(0, separator).Trim();
                    string value = line.Substring(separator + 1).Trim();
                    if (field == "Feature Name")
                    {
                        if (name != null) { return InvalidData; }
                        name = value;
                    }
                    if (field == "State")
                    {
                        if (state != null) { return InvalidData; }
                        state = value;
                    }
                }
            }
            if (name != Feature)
            {
                return InvalidData;
            }
            switch (state)
            {
                case "Enabled": return 0;
                case "Disabled": return ServiceDisabled;
                case "Enable Pending":
                case "EnablePending": return RebootRequired;
                case "Disable Pending":
                case "DisablePending": return ServicingBusy;
                default: return InvalidData;
            }
        }

        private static Tuple<int, string> RunDism(bool enable)
        {
            string operation = enable ? "/Enable-Feature /All /NoRestart /Quiet" : "/Get-FeatureInfo";
            ProcessStartInfo start = new ProcessStartInfo(
                Path.Combine(Environment.SystemDirectory, "dism.exe"),
                "/Online /English " + operation + " /FeatureName:" + Feature);
            return RunPlatformCommand(start, enable ? 1800000 : 120000);
        }

        private static Tuple<int, string> RunPlatformCommand(ProcessStartInfo start, int timeout)
        {
            start.WorkingDirectory = Environment.SystemDirectory;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardOutput = true;
            using (Process process = Process.Start(start))
            {
                Task<string> output = process.StandardOutput.ReadToEndAsync();
                if (!process.WaitForExit(timeout))
                {
                    process.Kill();
                    if (!process.WaitForExit(10000))
                    {
                        throw new System.TimeoutException("Windows servicing did not stop.");
                    }
                    return Tuple.Create(1460, string.Empty);
                }
                if (!output.Wait(10000))
                {
                    return Tuple.Create(1460, string.Empty);
                }
                return Tuple.Create(process.ExitCode, output.Result);
            }
        }
    }
}
