// SoAI Windows launcher SharingConflictWait [SharingConflictWait.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using Microsoft.Win32.SafeHandles;
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace SoAILauncher
{
    public sealed class SharingConflictWait : IDisposable
    {
        public const double OrdinarySeconds = 30;
        private const double InitialDelaySeconds = 0.25;
        private const double MaximumDelaySeconds = 2;
        private const double JitterRatio = 0.1;
        private static readonly Random Jitter = new Random();
        private readonly string source;
        private readonly string destination;
        private readonly string identity;
        private readonly SafeFileHandle sourceHandle;
        private readonly double allowanceSeconds;
        private readonly Stopwatch elapsed;
        private int attempt;

        private SharingConflictWait(string source, string destination, double allowanceSeconds)
        {
            this.source = LauncherPaths.ToNativeFilesystemPath(source);
            this.destination = LauncherPaths.ToNativeFilesystemPath(destination);
            this.allowanceSeconds = allowanceSeconds;
            sourceHandle = NativeFilesystemHandles.CreateFile(this.source, 0x80, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
            try
            {
                identity = ReadIdentity(sourceHandle);
            }
            catch
            {
                sourceHandle.Dispose();
                throw;
            }
            elapsed = Stopwatch.StartNew();
        }

        public static SharingConflictWait Begin(string source, string destination)
        {
            NativeImageAllowance allowance = NativeImageBudget.Calculate(OrdinarySeconds, new string[] { source }, new string[0], new string[0], 0);
            return new SharingConflictWait(source, destination, allowance.Seconds);
        }

        public static bool IsSharingConflict(Exception exception)
        {
            for (Exception current = exception; current != null; current = current.InnerException)
            {
                IOException failure = current as IOException;
                if (failure != null)
                {
                    int code = failure.HResult & 0xFFFF;
                    return (failure.HResult & unchecked((int)0xFFFF0000)) == unchecked((int)0x80070000) && (code == 32 || code == 33);
                }
            }
            return false;
        }

        public bool ShouldRetry(Exception exception)
        {
            if (sourceHandle.IsClosed) { throw new ObjectDisposedException("SharingConflictWait"); }
            double remaining = allowanceSeconds - elapsed.Elapsed.TotalSeconds;
            if (!IsSharingConflict(exception) || remaining <= 0 || File.Exists(destination) || Directory.Exists(destination))
            {
                return false;
            }
            double delay = Math.Min(MaximumDelaySeconds, InitialDelaySeconds * Math.Pow(2, Math.Min(attempt, 16)));
            lock (Jitter)
            {
                delay += delay * JitterRatio * Jitter.NextDouble();
            }
            Thread.Sleep(TimeSpan.FromSeconds(Math.Min(remaining, delay)));
            attempt++;
            if (!string.Equals(ReadIdentity(source), identity, StringComparison.Ordinal))
            {
                throw new IOException("A managed file changed while SoAI waited for another program to release it.", exception);
            }
            return true;
        }

        private static string ReadIdentity(string path)
        {
            using (SafeFileHandle handle = NativeFilesystemHandles.CreateFile(path, 0x80, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero))
            {
                return ReadIdentity(handle);
            }
        }

        private static string ReadIdentity(SafeFileHandle handle)
        {
            NativeFilesystemHandles.FileHandleInformation information;
            if (handle.IsInvalid || !NativeFilesystemHandles.GetFileInformationByHandle(handle, out information))
            {
                int failure = Marshal.GetLastWin32Error();
                if (failure == 2 || failure == 3) { return string.Empty; }
                throw new Win32Exception(failure, "A managed file identity could not be read.");
            }
            return string.Join(":", new string[]
            {
                information.VolumeSerial.ToString(CultureInfo.InvariantCulture),
                information.IndexHigh.ToString(CultureInfo.InvariantCulture),
                information.IndexLow.ToString(CultureInfo.InvariantCulture),
                (information.Attributes & 0x410).ToString(CultureInfo.InvariantCulture),
            });
        }

        public void Dispose()
        {
            sourceHandle.Dispose();
        }
    }
}
