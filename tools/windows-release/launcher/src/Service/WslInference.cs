// SoAI restricted WSL inference process ownership [WslInference.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal sealed class WslModelAccess : IDisposable
    {
        private readonly string modelRoot;
        private readonly string account;
        private readonly string journal;
        private readonly FileStream admission;
        private readonly string sharedModel;
        private List<SafeFileHandle> retained;
        private string activeModel;
        private FileStream receipt;

        internal WslModelAccess(LauncherPaths paths, string plugin)
        {
            account = WslDistribution.GuestAccount(paths, plugin);
            modelRoot = Path.Combine(paths.RootDirectory, "data", "models", plugin);
            journal = Path.Combine(paths.RootDirectory, "data", "state", "wsl-" + plugin + "-model-access");
            InitialUserProvisioningCommand.RequireTrustedAncestors(journal);
            admission = NativeFilesystemHandles.OpenAdmissionFile(journal + ".lock");
            try { admission.Lock(0, 1); }
            catch
            {
                admission.Dispose();
                throw;
            }
        }

        internal WslModelAccess(WslModelAccess owner)
        {
            modelRoot = owner.modelRoot;
            account = owner.account;
            journal = owner.journal + ".tokenizer";
            sharedModel = owner.activeModel;
        }

        internal void Recover()
        {
            if (admission != null)
            {
                using (var tokenizer = new WslModelAccess(this)) { tokenizer.Recover(); }
            }
            if (InitialUserProvisioningCommand.Exists(journal + ".pending"))
            {
                WslDistribution.RequireEntry(journal + ".pending", false);
                File.Delete(LauncherPaths.ToNativeFilesystemPath(journal + ".pending"));
            }
            if (InitialUserProvisioningCommand.Exists(journal)) { Revoke(); }
        }

        internal static bool IsManaged(string root, string model)
        {
            if (!model.StartsWith(root + @"\", StringComparison.OrdinalIgnoreCase)) { return false; }
            foreach (string part in model.Substring(root.Length + 1).Split('\\'))
            {
                if (part.Length == 0 || part.EndsWith(".", StringComparison.Ordinal)
                    || part.EndsWith(" ", StringComparison.Ordinal) || part.IndexOf(':') >= 0)
                {
                    throw new InvalidDataException("Invalid guest model directory.");
                }
            }
            return true;
        }

        internal static bool ChangeAccess(DirectorySecurity security, SecurityIdentifier service, bool grant, bool parent)
        {
            FileSystemAccessRule read = parent
                ? new FileSystemAccessRule(service, FileSystemRights.Traverse | FileSystemRights.ReadAttributes | FileSystemRights.Synchronize,
                    InheritanceFlags.None, PropagationFlags.None, AccessControlType.Allow)
                : new FileSystemAccessRule(service, FileSystemRights.Read | FileSystemRights.Synchronize,
                    InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                    PropagationFlags.None, AccessControlType.Allow);
            FileSystemAccessRule traverse = new FileSystemAccessRule(service, FileSystemRights.Traverse | FileSystemRights.Synchronize,
                InheritanceFlags.ContainerInherit, PropagationFlags.None, AccessControlType.Allow);
            bool hasRead = false;
            bool hasTraverse = false;
            foreach (FileSystemAccessRule entry in security.GetAccessRules(true, true, typeof(SecurityIdentifier)))
            {
                if (!entry.IdentityReference.Equals(service)) { continue; }
                if (grant || entry.IsInherited || entry.AccessControlType != AccessControlType.Allow
                    || entry.PropagationFlags != PropagationFlags.None)
                {
                    throw new UnauthorizedAccessException("Unexpected model permissions for the guest service.");
                }
                if (!hasRead && entry.FileSystemRights == read.FileSystemRights && entry.InheritanceFlags == read.InheritanceFlags)
                {
                    hasRead = true;
                }
                else if (!parent && !hasTraverse && entry.FileSystemRights == traverse.FileSystemRights && entry.InheritanceFlags == traverse.InheritanceFlags)
                {
                    hasTraverse = true;
                }
                else { throw new UnauthorizedAccessException("Unexpected model access rule for the guest service."); }
            }
            if (grant)
            {
                security.AddAccessRule(read);
                if (!parent) { security.AddAccessRule(traverse); }
                return true;
            }
            if (hasTraverse && !hasRead) { throw new UnauthorizedAccessException("Incomplete guest model permissions."); }
            if (hasTraverse) { security.RemoveAccessRuleSpecific(traverse); }
            if (hasRead) { security.RemoveAccessRuleSpecific(read); }
            return hasRead;
        }

        internal static bool SharedDirectory(string path, string shared)
        {
            return path != null && shared != null && (string.Equals(shared, path, StringComparison.OrdinalIgnoreCase)
                || shared.StartsWith(path + @"\", StringComparison.OrdinalIgnoreCase));
        }

        private Dictionary<string, DirectorySecurity> AccessChanges(string model, SecurityIdentifier service, bool grant)
        {
            Dictionary<string, DirectorySecurity> changes = new Dictionary<string, DirectorySecurity>();
            string data = Path.GetDirectoryName(Path.GetDirectoryName(modelRoot));
            for (string path = model; !string.Equals(path, data, StringComparison.OrdinalIgnoreCase); path = Path.GetDirectoryName(path))
            {
                if (SharedDirectory(path, sharedModel)) { break; }
                string native = LauncherPaths.ToNativeFilesystemPath(path);
                DirectorySecurity security = Directory.GetAccessControl(native);
                if (ChangeAccess(security, service, grant, path != model)) { changes.Add(native, security); }
            }
            return changes;
        }

        internal static void ApplyAccessChanges(string model, Dictionary<string, DirectorySecurity> changes)
        {
            string nativeModel = LauncherPaths.ToNativeFilesystemPath(model);
            foreach (var change in changes)
            {
                if (change.Key == nativeModel)
                {
                    Directory.SetAccessControl(change.Key, change.Value);
                    continue;
                }
                RawSecurityDescriptor descriptor = new RawSecurityDescriptor(change.Value.GetSecurityDescriptorBinaryForm(), 0);
                if ((descriptor.ControlFlags & ControlFlags.DiscretionaryAclAutoInherited) != 0)
                {
                    descriptor.SetFlags(descriptor.ControlFlags | ControlFlags.DiscretionaryAclAutoInheritRequired);
                }
                InstallationSecurity.Protect(change.Key, descriptor.GetSddlForm(AccessControlSections.Access));
            }
        }

        private SecurityIdentifier ServiceIdentity()
        {
            return (SecurityIdentifier)new NTAccount(account).Translate(typeof(SecurityIdentifier));
        }

        private static void VerifyContents(string model)
        {
            Stack<string> directories = new Stack<string>();
            directories.Push(model);
            while (directories.Count != 0)
            {
                foreach (string entry in Directory.EnumerateFileSystemEntries(LauncherPaths.ToNativeFilesystemPath(directories.Pop())))
                {
                    bool directory = (File.GetAttributes(entry) & FileAttributes.Directory) != 0;
                    WslDistribution.RequireEntry(entry, directory);
                    if (directory) { directories.Push(entry); }
                }
            }
        }

        internal void RetainReceipt(string path)
        {
            receipt = File.Open(LauncherPaths.ToNativeFilesystemPath(path), FileMode.Open, FileAccess.Read, FileShare.Read);
        }

        internal static string ModelDirectory(string path)
        {
            if (!path.EndsWith(".gguf", StringComparison.OrdinalIgnoreCase) || Directory.Exists(path)) { return path; }
            return Path.GetDirectoryName(path);
        }

        internal void Retain(string path)
        {
            string model = ModelDirectory(path);
            if (model != path && !IsManaged(modelRoot, model))
            {
                throw new InvalidDataException("A GGUF launch requires a dedicated managed model directory.");
            }
            retained = NativeFilesystemHandles.RetainDirectoryAncestors(model);
            InitialUserProvisioningCommand.RequireTrustedAncestors(model);
            string identity = WslDistribution.RequireEntry(model, true);
            VerifyContents(model);
            if (!IsManaged(modelRoot, model)) { return; }
            if (string.Equals(model, sharedModel, StringComparison.OrdinalIgnoreCase)) { return; }
            if (SharedDirectory(model, sharedModel) || SharedDirectory(sharedModel, model))
            {
                throw new InvalidDataException("Overlapping guest model directories.");
            }
            string native = LauncherPaths.ToNativeFilesystemPath(model);
            if (model != path) { WslDistribution.RequireEntry(path, false); }
            else if (!File.Exists(Path.Combine(native, "config.json")) && !File.Exists(Path.Combine(native, "model_index.json")))
            {
                throw new InvalidDataException("No model configuration in the selected directory.");
            }
            SecurityIdentifier service = ServiceIdentity();
            var changes = AccessChanges(model, service, true);
            NativeFilesystemHandles.WriteNewDurableFile(journal + ".pending", identity + "|" + service.Value + "|" + model);
            File.Move(LauncherPaths.ToNativeFilesystemPath(journal + ".pending"), LauncherPaths.ToNativeFilesystemPath(journal));
            activeModel = model;
            ApplyAccessChanges(model, changes);
        }

        private void Revoke()
        {
            WslDistribution.RequireEntry(journal, false);
            string path = LauncherPaths.ToNativeFilesystemPath(journal);
            string[] record = File.ReadAllText(path, new UTF8Encoding(false, true)).Split('|');
            SecurityIdentifier service = ServiceIdentity();
            if (record.Length != 3 || record[1] != service.Value || !IsManaged(modelRoot, record[2])
                || Path.GetFullPath(record[2]) != record[2] || (activeModel != null && activeModel != record[2]))
            {
                throw new InvalidDataException("Invalid guest model access record.");
            }
            string model = record[2];
            List<SafeFileHandle> recovery = activeModel == null ? NativeFilesystemHandles.RetainDirectoryAncestors(model) : null;
            try
            {
                InitialUserProvisioningCommand.RequireTrustedAncestors(model);
                if (WslDistribution.RequireEntry(model, true) != record[0])
                {
                    throw new InvalidDataException("Guest model storage changed.");
                }
                VerifyContents(model);
                ApplyAccessChanges(model, AccessChanges(model, service, false));
                File.Delete(path);
            }
            finally
            {
                if (recovery != null) { foreach (SafeFileHandle handle in recovery) { handle.Dispose(); } }
            }
        }

        public void Dispose()
        {
            try
            {
                if (activeModel != null) { Revoke(); }
            }
            finally
            {
                if (receipt != null) { receipt.Dispose(); }
                if (retained != null) { foreach (SafeFileHandle handle in retained) { handle.Dispose(); } }
                if (admission != null) { admission.Dispose(); }
            }
        }
    }

    internal sealed class WslInference : IDisposable
    {
        internal const string Command = "--soai-wsl-serve";
        private const int TokenizerLimit = 32 * 1024 * 1024;
        private const int TokenizerPrefix = 0x4e4b4f54;
        private bool tokenizer;
        private const string PipePrefix = "SoAI-WSL-";
        private readonly NamedPipeClientStream connection;
        private Process client;
        private FileStream package;
        private Task<string> acknowledgment;
        private Task<int> failureDetail;
        private readonly TaskCompletionSource<bool> exited = new TaskCompletionSource<bool>();

        internal static NamedPipeServerStream OpenControl(string account, string instance)
        {
            PipeSecurity security = new PipeSecurity();
            security.SetAccessRuleProtection(true, false);
            security.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                PipeAccessRights.FullControl, AccessControlType.Allow));
            security.AddAccessRule(new PipeAccessRule(new NTAccount(account), PipeAccessRights.ReadWrite,
                AccessControlType.Allow));
            return new NamedPipeServerStream(PipePrefix + instance, PipeDirection.InOut, 1,
                PipeTransmissionMode.Byte, PipeOptions.Asynchronous, 4096, 4096, security);
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe, out uint processId);

        internal static int WaitForServer(NamedPipeServerStream control, int servicePid, byte[] options, string[] request,
            WslModelAccess models, WslDistribution distribution)
        {
            uint processId;
            if (!control.WaitForConnectionAsync().Wait(30000)
                || !GetNamedPipeClientProcessId(control.SafePipeHandle, out processId) || processId != servicePid)
            {
                throw new UnauthorizedAccessException("Could not verify the guest service.");
            }
            if (!control.WriteAsync(options, 0, options.Length).Wait(15000))
            {
                throw new TimeoutException("The guest did not accept the inference options.");
            }
            if (request[4] == "0")
            {
                Task<int> response = Task.Run(() => new BinaryReader(control, Encoding.UTF8, true).ReadInt32());
                if (!response.Wait(50000) || response.Result < -1) { return 1; }
                string body = response.Result == -1 ? @"{""error"":""model_assets_incomplete""}" :
                    @"{""counts"":[" + response.Result.ToString(CultureInfo.InvariantCulture) + "]}";
                byte[] encoded = Encoding.UTF8.GetBytes(body);
                Console.OpenStandardOutput().Write(encoded, 0, encoded.Length);
                return response.Result == -1 ? 3 : 0;
            }
            byte[] result = new byte[1];
            Task<int> reply = control.ReadAsync(result, 0, 1);
            Stream input = Console.OpenStandardInput();
            while (true)
            {
                Task<int> next = Task.Run(() => input.ReadByte());
                if (Task.WaitAny(next, reply) != 0) { return 1; }
                if (next.Result == -1) { break; }
                if (next.Result != '+') { return 1; }
                string identity = null;
                Task<string[]> read = Task.Run(() =>
                {
                    identity = Encoding.ASCII.GetString(new BinaryReader(input, Encoding.UTF8, true).ReadBytes(32));
                    Guid parsed;
                    if (!Guid.TryParseExact(identity, "N", out parsed)) { throw new InvalidDataException("Invalid tokenizer identity."); }
                    return ReadFrame(input);
                });
                if (!read.Wait(15000)) { return 1; }
                string[] fields = read.Result;
                if (fields.Length != 4 || fields[0] != request[3] || fields[1] != "0") { return 1; }
                int count = -2;
                using (var access = new WslModelAccess(models))
                {
                    byte[] payload;
                    string[] selected = PrepareRequest(fields, request[1], request[2], access, distribution, out payload);
                    byte[] directory = Encoding.UTF8.GetBytes(selected[5] + "\n");
                    byte[] length = BitConverter.GetBytes(directory.Length + payload.Length);
                    control.WriteByte(1);
                    control.Write(length, 0, length.Length);
                    if (!control.WriteAsync(directory, 0, directory.Length).Wait(5000)
                        || !control.WriteAsync(payload, 0, payload.Length).Wait(15000)
                        || !reply.Wait(50000) || reply.Result != 1 || result[0] != 1) { return 1; }
                    Task<int> response = Task.Run(() => new BinaryReader(control, Encoding.UTF8, true).ReadInt32());
                    if (!response.Wait(3000)) { return 1; }
                    count = response.Result;
                }
                reply = control.ReadAsync(result, 0, 1);
                Console.WriteLine("SOAI-TOKEN " + identity + " " + count.ToString(CultureInfo.InvariantCulture));
            }
            control.WriteByte(0);
            return reply.Wait(55000) && reply.Result == 1 && result[0] == 0 ? 0 : 1;
        }

        internal static string[] ReadFrame(Stream input)
        {
            BinaryReader reader = new BinaryReader(input, new UTF8Encoding(false, true), true);
            int length = reader.ReadInt32();
            bool tokenizer = length == TokenizerPrefix;
            if (tokenizer && !Int32.TryParse(Encoding.ASCII.GetString(reader.ReadBytes(8)), NumberStyles.None,
                CultureInfo.InvariantCulture, out length)) { throw new InvalidDataException("Invalid tokenizer header."); }
            if (length <= 0 || length > (tokenizer ? TokenizerLimit : 65536)) { throw new InvalidDataException("Invalid inference request size."); }
            byte[] frame = reader.ReadBytes(length);
            if (frame.Length != length) { throw new EndOfStreamException(); }
            string[] fields = new UTF8Encoding(false, true).GetString(frame).Split(new char[] { '\n' }, 5);
            if (tokenizer != (fields.Length >= 2 && fields[1] == "0"))
            {
                throw new InvalidDataException("Invalid guest request mode.");
            }
            return fields;
        }

        internal static string[] Request(string instance, string filesystem, WslModelAccess models, WslDistribution distribution, out byte[] options)
        {
            Task<string[]> read = Task.Run(() => ReadFrame(Console.OpenStandardInput()));
            if (!read.Wait(15000)) { throw new TimeoutException("Inference request expired."); }
            return PrepareRequest(read.Result, instance, filesystem, models, distribution, out options);
        }

        private static string[] PrepareRequest(string[] fields, string instance, string filesystem, WslModelAccess models,
            WslDistribution distribution, out byte[] options)
        {
            ushort port;
            if (fields.Length != 4 || (fields[1] != "0" && fields[3].Length > 16384) || fields[3].IndexOfAny(new char[] { '\0', '\r' }) >= 0
                || !WslDistribution.ValidDigest(fields[0])
                || !UInt16.TryParse(fields[1], NumberStyles.None, CultureInfo.InvariantCulture, out port) || (port == 0 && fields[1] != "0")
                || fields[2].Length < 4 || fields[2].IndexOfAny(Path.GetInvalidPathChars()) >= 0
                || fields[2][1] != ':' || fields[2][2] != '\\' || fields[2].IndexOf(':', 2) >= 0
                || Path.GetFullPath(fields[2]) != fields[2])
            {
                throw new InvalidDataException("Invalid inference request.");
            }
            options = Encoding.UTF8.GetBytes(fields[3] + "\n");
            if (options.Length > (port == 0 ? TokenizerLimit : 16385)) { throw new InvalidDataException("Oversized guest options."); }
            string ownership = distribution.VerifyReceipt(fields[0], models);
            models.Retain(fields[2]);
            return new string[] { Command, instance, filesystem, fields[0], fields[1], fields[2],
                options.Length.ToString(CultureInfo.InvariantCulture), ownership };
        }

        internal WslInference(string instance)
        {
            Guid parsed;
            if (!Guid.TryParseExact(instance, "N", out parsed)) { throw new InvalidDataException(); }
            connection = new NamedPipeClientStream(".", PipePrefix + instance, PipeDirection.InOut,
                PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
        }

        internal void Start(WslDistribution distribution, string[] arguments, Action stop)
        {
            tokenizer = arguments[4] == "0";
            connection.Connect(15000);
            string packageDigest;
            package = distribution.OpenPackage(out packageDigest);
            ProcessStartInfo start = distribution.InferenceStart(arguments[2], arguments[3], arguments[4], arguments[5], arguments[7], packageDigest);
            start.RedirectStandardInput = true;
            start.RedirectStandardOutput = true;
            start.RedirectStandardError = true;
            client = new Process { StartInfo = start, EnableRaisingEvents = true };
            client.Exited += delegate { exited.TrySetResult(true); };
            if (!client.Start()) { throw new InvalidOperationException("Guest server could not start."); }
            failureDetail = Task.Run(() => WslPlatform.GuestFailureDetail(client.StandardError));
            acknowledgment = client.StandardOutput.ReadLineAsync();
            Task disconnected = ServeControl(arguments[6]);
            Task.WhenAny(disconnected, exited.Task).ContinueWith(delegate(Task<Task> completed)
            {
                if (completed.Result == disconnected && disconnected.IsFaulted)
                {
                    Trace.TraceWarning("WSL control channel lost: {0}", disconnected.Exception.GetType().Name);
                }
                stop();
            }, TaskScheduler.Default);
        }

        private async Task ServeControl(string size)
        {
            int length;
            if (!Int32.TryParse(size, NumberStyles.None, CultureInfo.InvariantCulture, out length)
                || length < 2 || length > (tokenizer ? TokenizerLimit : 16385)) { throw new InvalidDataException("Invalid guest options size."); }
            await ForwardInput(length).ConfigureAwait(false);
            byte[] command = new byte[1];
            while (await connection.ReadAsync(command, 0, 1).ConfigureAwait(false) == 1 && command[0] != 0)
            {
                if (tokenizer || command[0] != 1) { throw new InvalidDataException("Unknown inference command."); }
                int bytes = new BinaryReader(connection, Encoding.UTF8, true).ReadInt32();
                if (bytes < 4 || bytes > TokenizerLimit) { throw new InvalidDataException("Invalid tokenizer command."); }
                await ForwardInput(bytes).ConfigureAwait(false);
                int count;
                if (!Int32.TryParse(await acknowledgment.ConfigureAwait(false), NumberStyles.AllowLeadingSign,
                    CultureInfo.InvariantCulture, out count) || count < -2) { throw new InvalidDataException("Invalid token count."); }
                acknowledgment = client.StandardOutput.ReadLineAsync();
                connection.WriteByte(1);
                await connection.WriteAsync(BitConverter.GetBytes(count), 0, 4).ConfigureAwait(false);
            }
        }

        private async Task ForwardInput(int length)
        {
            byte[] options = new byte[length];
            int offset = 0;
            while (offset < length)
            {
                int count = await connection.ReadAsync(options, offset, length - offset).ConfigureAwait(false);
                if (count == 0) { throw new EndOfStreamException(); }
                offset += count;
            }
            await client.StandardInput.BaseStream.WriteAsync(options, 0, length).ConfigureAwait(false);
            await client.StandardInput.BaseStream.FlushAsync().ConfigureAwait(false);
        }

        internal int Shutdown()
        {
            client.StandardInput.Close();
            if (!client.WaitForExit(45000)) { throw new TimeoutException("Guest server shutdown was not verified."); }
            int count = -2;
            int status = WslPlatform.GuestExitCode(client.ExitCode, failureDetail);
            bool stopped = status == 0 && acknowledgment.Wait(3000) && (tokenizer
                ? Int32.TryParse(acknowledgment.Result, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out count) && count >= -1
                : acknowledgment.Result == "stopped");
            if (connection.IsConnected)
            {
                try
                {
                    if (tokenizer) { connection.Write(BitConverter.GetBytes(stopped ? count : -2), 0, 4); }
                    else { connection.WriteByte((byte)(stopped ? 0 : 1)); }
                }
                catch (IOException) { Trace.TraceWarning("WSL launcher exited before shutdown acknowledgment."); }
            }
            return ShutdownStatus(status, stopped);
        }

        internal static int ShutdownStatus(int status, bool acknowledged)
        {
            return status != 0 ? status : acknowledged ? 0 : 1;
        }

        public void Dispose()
        {
            connection.Dispose();
            if (package != null) { package.Dispose(); }
            if (client != null) { client.Dispose(); }
        }
    }
}
