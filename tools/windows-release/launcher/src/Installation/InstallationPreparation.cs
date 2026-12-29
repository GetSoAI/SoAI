// SoAI Windows installation preparation [InstallationPreparation.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;

namespace SoAILauncher
{
    internal static class InstallationPreparation
    {
        private const int PreparationTimeoutMilliseconds = 18000000;

        internal static void RequireIndependentInstallTarget(LauncherPaths paths, string[] arguments)
        {
            if (LauncherCommand.IsInstallDepsCommand(arguments)) { return; }
            string target = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "SoAI");
            for (int index = 1; index < arguments.Length; index++)
            {
                string argument = arguments[index];
                if (argument == "--status-file" || argument == "-status-file") { index++; continue; }
                if (argument == "--target" || argument == "-target")
                {
                    if (++index >= arguments.Length) { throw new ArgumentException("--target requires a non-empty value."); }
                    target = arguments[index];
                }
                else if (argument.StartsWith("--target=", StringComparison.Ordinal)) { target = argument.Substring(9); }
            }
            if (String.IsNullOrWhiteSpace(target)) { throw new ArgumentException("--target requires a non-empty value."); }
            string source = Path.GetFullPath(paths.RootDirectory).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            string destination = Path.GetFullPath(target).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            if (!String.Equals(source, destination, StringComparison.OrdinalIgnoreCase)
                && (source.StartsWith(destination, StringComparison.OrdinalIgnoreCase) || destination.StartsWith(source, StringComparison.OrdinalIgnoreCase)))
            { throw new InvalidOperationException("Source and target installations must not contain each other."); }
        }

        public static int PrepareInstallRuntime(LauncherPaths paths, string[] args)
        {
            if (!LauncherCommand.IsInstallCommand(args))
            {
                return 0;
            }
            return RunInstallerSupportScript(paths, delegate(string powershell, string script, string operationDirectory, List<SafeFileHandle> retainedHandles)
            {
                Mutex bootstrapGate = null;
                try
                {
                    bool missingPython = !File.Exists(LauncherPaths.ToNativeFilesystemPath(paths.ResolveStandalonePythonExecutable()));
                    string preflightArguments = "-PreflightOnly";
                    if (missingPython)
                    {
                        string identityPath = Path.Combine(paths.RootDirectory, "release-info-v1.json");
                        RetainInstallPath(identityPath, retainedHandles);
                        RetainInstallPath(Path.Combine(paths.RootDirectory, "VERSION"), retainedHandles);
                        RetainInstallPath(paths.BackendMain, retainedHandles);

                        bootstrapGate = NativeFilesystemHandles.OpenInstallerBootstrapGate(paths.RootDirectory);
                        preflightArguments += " -InstallRoot " + BackendProcess.Quote(paths.RootDirectory);
                    }
                    int result = RunInstallPreparation(powershell, script, operationDirectory, preflightArguments, "preflight.log");
                    if (result != 0)
                    {
                        return result;
                    }
                    if (missingPython)
                    {
                        return RunInstallPreparation(
                            powershell, script, operationDirectory,
                            "-BootstrapOnly -InstallRoot " + BackendProcess.Quote(paths.RootDirectory)
                                + " -DiagnosticRoot " + BackendProcess.Quote(Path.Combine(operationDirectory, "runtime")), "bootstrap.log");
                    }
                    return RunInstallPreparation(
                        powershell, script, operationDirectory,
                        "-VisualCppRuntimeOnly -InstallRoot " + BackendProcess.Quote(paths.RootDirectory)
                            + " -DiagnosticRoot " + BackendProcess.Quote(Path.Combine(operationDirectory, "runtime")), "visual-cpp-runtime.log");
                }
                finally
                {
                    if (bootstrapGate != null) { bootstrapGate.Dispose(); }
                }
            });
        }

        public static int SecureInstallation(LauncherPaths paths, bool completeInstallation)
        {
            return RunInstallerSupportScript(paths, delegate(string powershell, string script, string operationDirectory, List<SafeFileHandle> retainedHandles)
            {
                return RunInstallPreparation(
                    powershell, script, operationDirectory,
                    "-SecureAccessOnly -InstallRoot " + BackendProcess.Quote(paths.RootDirectory)
                        + " -DiagnosticRoot " + BackendProcess.Quote(Path.Combine(operationDirectory, "runtime"))
                        + (completeInstallation ? " -CompleteInstallation" : ""), "secure-access.log");
            });
        }

        public static int CompleteInstallation(LauncherPaths paths, string[] args, bool publishCompletion)
        {
            if (publishCompletion)
            {
                BackendProcess.ConfigureBackendEnvironment(paths);
                int migrationExit = RunDependencyCompletion(paths, args, "migrations");
                if (migrationExit != 0) { return migrationExit; }
            }
            int exitCode = SecureInstallation(paths, true);
            if (exitCode != 0)
            {
                return exitCode;
            }
            Console.WriteLine(ServiceRegistration.Register(paths.RootDirectory)
                ? "SoAI registered its Windows background service."
                : "SoAI updated its Windows background service.");
            if (publishCompletion)
            {
                return RunDependencyCompletion(paths, args, "publish");
            }
            return 0;
        }

        private static int RunDependencyCompletion(LauncherPaths paths, string[] args, string phase)
        {
            string[] completionArguments = new string[args.Length + 1];
            Array.Copy(args, completionArguments, args.Length);
            completionArguments[args.Length] = "--soai-completion-phase=" + phase;
            using (NativeBackendJob job = NativeBackendJob.StartConsoleProcess(
                NativeBackendJob.ResolveProcessPath(paths.ResolveLaunchPythonExecutable(), preserveExecutableNamespace: true),
                "-P -m app.windows_install_completion" + BackendProcess.BuildArgumentString(completionArguments), paths.RootDirectory))
            {
                if (!job.ProcessHandle.WaitForExit(1200000))
                { throw new TimeoutException("Dependency completion exceeded its bounded deadline. Preserve its installation evidence."); }
                return job.ExitCode;
            }
        }

        private static int RunInstallerSupportScript(LauncherPaths paths, Func<string, string, string, List<SafeFileHandle>, int> operation)
        {
            if (!PrivilegeState.IsElevated())
            {
                throw new InvalidOperationException("Runtime preparation requires administrator access.");
            }
            string systemRoot = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            string stagingParent = Path.Combine(systemRoot, "Temp");
            string powershell = Path.Combine(systemRoot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
            if (stagingParent.Length > 160 || powershell.Length >= 260 || !File.Exists(powershell))
            {
                throw new InvalidOperationException("Windows runtime preflight requires a usable short system temporary path and native PowerShell host.");
            }
            List<SafeFileHandle> retainedHandles = new List<SafeFileHandle>();
            string operationDirectory = null;
            bool succeeded = false;
            try
            {
                RetainInstallPath(stagingParent, retainedHandles);
                RetainInstallPath(paths.RootDirectory, retainedHandles);
                string scriptSource = Path.Combine(paths.RootDirectory, "installer-support", "Install-SoAIRuntime.ps1");
                string metadataSource = Path.Combine(paths.RootDirectory, "installer-support", "dependencies-v1.json");
                string ownershipSource = Path.Combine(paths.RootDirectory, "installer-support", "Shared-SoAIResourceOwnership.ps1");
                RetainInstallPath(scriptSource, retainedHandles);
                RetainInstallPath(metadataSource, retainedHandles);
                RetainInstallPath(ownershipSource, retainedHandles);
                operationDirectory = CreateInstallOperationDirectory(stagingParent);
                File.WriteAllText(Path.Combine(operationDirectory, "install-root.txt"), paths.RootDirectory, Encoding.UTF8);
                string script = Path.Combine(operationDirectory, "Install-SoAIRuntime.ps1");
                File.Copy(LauncherPaths.ToNativeFilesystemPath(scriptSource), LauncherPaths.ToNativeFilesystemPath(script), false);
                File.Copy(LauncherPaths.ToNativeFilesystemPath(metadataSource), LauncherPaths.ToNativeFilesystemPath(Path.Combine(operationDirectory, "dependencies-v1.json")), false);
                File.Copy(LauncherPaths.ToNativeFilesystemPath(ownershipSource), LauncherPaths.ToNativeFilesystemPath(Path.Combine(operationDirectory, "Shared-SoAIResourceOwnership.ps1")), false);
                int result = operation(powershell, script, operationDirectory, retainedHandles);
                succeeded = result == 0;
                return result;
            }
            catch (Exception exception)
            {
                if (operationDirectory != null)
                {
                    try
                    {
                        File.WriteAllText(Path.Combine(operationDirectory, "preparation-error.txt"), exception.ToString(), Encoding.UTF8);
                    }
                    catch (Exception diagnosticException)
                    {
                        throw new AggregateException("Windows runtime preparation failed and its diagnostic record could not be saved.", exception, diagnosticException);
                    }
                }
                throw;
            }
            finally
            {
                foreach (SafeFileHandle handle in retainedHandles)
                {
                    handle.Dispose();
                }
                if (operationDirectory != null)
                {
                    if (succeeded)
                    {
                        Directory.Delete(operationDirectory, true);
                    }
                    else
                    {
                        Console.Error.WriteLine("Windows runtime preparation evidence: " + operationDirectory);
                    }
                }
            }
        }


        private static int RunInstallPreparation(string powershell, string script, string directory, string arguments, string logName)
        {
            string previousTemp = Environment.GetEnvironmentVariable("TEMP");
            string previousTmp = Environment.GetEnvironmentVariable("TMP");
            try
            {
                Environment.SetEnvironmentVariable("TEMP", directory);
                Environment.SetEnvironmentVariable("TMP", directory);
                using (NativeBackendJob job = NativeBackendJob.StartProcess(
                    powershell, "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " + BackendProcess.Quote(script) + " " + arguments,
                    directory, Path.Combine(directory, logName), false))
                {
                    if (!job.ProcessHandle.WaitForExit(PreparationTimeoutMilliseconds))
                    {
                        throw new TimeoutException("Windows runtime preparation exceeded its bounded deadline. Its diagnostic evidence has been retained.");
                    }
                    return job.ExitCode;
                }
            }
            finally
            {
                Environment.SetEnvironmentVariable("TEMP", previousTemp);
                Environment.SetEnvironmentVariable("TMP", previousTmp);
            }
        }

        private static void RetainInstallPath(string path, List<SafeFileHandle> handles)
        {
            string current = Path.GetFullPath(path);
            while (!string.IsNullOrEmpty(current))
            {
                string nativePath = LauncherPaths.ToNativeFilesystemPath(current);
                bool isDirectory = Directory.Exists(nativePath);
                SafeFileHandle handle = OpenInstallPath(nativePath, isDirectory ? 0x80U : 0x81U, isDirectory ? 3U : 1U, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
                if (handle.IsInvalid)
                {
                    int errorCode = Marshal.GetLastWin32Error();
                    handle.Dispose();
                    throw new Win32Exception(errorCode, "An installer input or system temporary ancestor cannot be retained safely.");
                }
                INSTALL_PATH_ATTRIBUTES information;
                if (!GetInstallPathAttributes(handle, 9, out information, Marshal.SizeOf(typeof(INSTALL_PATH_ATTRIBUTES)))
                    || (information.Attributes & 0x400) != 0)
                {
                    handle.Dispose();
                    throw new InvalidOperationException("Installer inputs and staging ancestors must not be reparse points.");
                }
                handles.Add(handle);
                current = Path.GetDirectoryName(current);
            }
        }

        private static string CreateInstallOperationDirectory(string parent)
        {
            DirectorySecurity security = new DirectorySecurity();
            security.SetAccessRuleProtection(true, false);
            foreach (WellKnownSidType identity in new WellKnownSidType[] { WellKnownSidType.LocalSystemSid, WellKnownSidType.BuiltinAdministratorsSid })
            {
                security.AddAccessRule(new FileSystemAccessRule(
                    new SecurityIdentifier(identity, null), FileSystemRights.FullControl,
                    InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                    PropagationFlags.None, AccessControlType.Allow));
            }
            byte[] descriptor = security.GetSecurityDescriptorBinaryForm();
            IntPtr nativeDescriptor = Marshal.AllocHGlobal(descriptor.Length);
            try
            {
                Marshal.Copy(descriptor, 0, nativeDescriptor, descriptor.Length);
                INSTALL_DIRECTORY_SECURITY attributes = new INSTALL_DIRECTORY_SECURITY();
                attributes.Length = Marshal.SizeOf(typeof(INSTALL_DIRECTORY_SECURITY));
                attributes.Descriptor = nativeDescriptor;
                for (int attempt = 0; attempt < 3; attempt++)
                {
                    string path = Path.Combine(parent, "SoAI-" + Guid.NewGuid().ToString("N"));
                    if (CreateInstallDirectory(path, ref attributes))
                    {
                        return path;
                    }
                    int error = Marshal.GetLastWin32Error();
                    if (error != 183 || attempt == 2)
                    {
                        throw new Win32Exception(error, "Could not allocate exclusive installer staging.");
                    }
                }
                throw new InvalidOperationException("Installer staging allocation has no result.");
            }
            finally
            {
                Marshal.FreeHGlobal(nativeDescriptor);
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct INSTALL_PATH_ATTRIBUTES
        {
            public uint Attributes;
            public uint ReparseTag;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct INSTALL_DIRECTORY_SECURITY
        {
            public int Length;
            public IntPtr Descriptor;
            public bool Inherit;
        }

        [DllImport("kernel32.dll", EntryPoint = "CreateFileW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern SafeFileHandle OpenInstallPath(string path, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);

        [DllImport("kernel32.dll", EntryPoint = "GetFileInformationByHandleEx", SetLastError = true)]
        private static extern bool GetInstallPathAttributes(SafeFileHandle handle, int informationClass, out INSTALL_PATH_ATTRIBUTES information, int size);

        [DllImport("kernel32.dll", EntryPoint = "CreateDirectoryW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateInstallDirectory(string path, ref INSTALL_DIRECTORY_SECURITY security);
    }
}
