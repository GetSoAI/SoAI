// SoAI Windows launcher BackendServiceConnection [BackendServiceConnection.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal sealed class BackendServiceConnection
    {
        private const int MaximumMessageLength = 64;
        private readonly NamedPipeServerStream pipe;
        private readonly StreamReader reader;
        private readonly StreamWriter writer;
        private readonly object writeLock = new object();
        private readonly char[] buffer = new char[1];

        public BackendServiceConnection(NamedPipeServerStream pipe)
        {
            this.pipe = pipe;
            this.reader = new StreamReader(pipe, new UTF8Encoding(false), false, 1024, true);
            this.writer = new StreamWriter(pipe, new UTF8Encoding(false), 1024, true);
            this.writer.AutoFlush = true;
        }

        public bool ReadySent { get; private set; }

        public bool Committed { get; set; }

        public async Task<string> ReadMessageAsync()
        {
            StringBuilder message = new StringBuilder();
            while (true)
            {
                if (await reader.ReadAsync(buffer, 0, 1) == 0)
                {
                    return null;
                }
                if (buffer[0] == '\n')
                {
                    return message.ToString().TrimEnd('\r');
                }
                if (message.Length >= MaximumMessageLength)
                {
                    throw new InvalidDataException("A SoAI window sent an oversized service message.");
                }
                message.Append(buffer[0]);
            }
        }

        public void Send(string message)
        {
            lock (writeLock)
            {
                try
                {
                    writer.WriteLine(message);
                    if (string.Equals(message, "READY", StringComparison.Ordinal))
                    {
                        ReadySent = true;
                    }
                }
                catch (IOException)
                {
                }
                catch (ObjectDisposedException)
                {
                }
            }
        }

        public void Close()
        {
            lock (writeLock)
            {
                try
                {
                    writer.Dispose();
                }
                catch (IOException)
                {
                }
                finally
                {
                    try
                    {
                        reader.Dispose();
                    }
                    finally
                    {
                        pipe.Dispose();
                    }
                }
            }
        }
    }
}
