// SoAI Windows launcher DiscoveryProbe [DiscoveryProbe.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Net;
using System.Runtime.ExceptionServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace SoAILauncher
{
    internal static class DiscoveryProbe
    {
        static DiscoveryProbe()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
        }

        private static readonly int[] Ports = new int[]
        {
            7950,
            7951,
            7952,
            7953,
            7954,
            7955,
            7956,
            7957,
            7958,
            7959,
            7960
        };

        private static readonly TimeSpan DiscoveryProbeTimeout = TimeSpan.FromMilliseconds(650);
        private static readonly string[] Schemes = new string[] { "http", "https" };
        private static readonly string[] Hosts = new string[] { "127.0.0.1", "localhost" };
        private static readonly JavaScriptSerializer Serializer = new JavaScriptSerializer();

        public static async Task<EndpointInfo> WaitForEndpointAsync(TimeSpan interval, TimeSpan total, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            if (total <= TimeSpan.Zero)
            {
                return null;
            }
            using (CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                deadline.CancelAfter(total);
                while (!deadline.IsCancellationRequested)
                {
                    EndpointInfo endpoint;
                    try
                    {
                        endpoint = await TryResolveAsync(deadline.Token);
                    }
                    catch (OperationCanceledException)
                    {
                        if (!deadline.IsCancellationRequested)
                        {
                            throw;
                        }
                        token.ThrowIfCancellationRequested();
                        return null;
                    }
                    if (endpoint != null)
                    {
                        token.ThrowIfCancellationRequested();
                        if (deadline.IsCancellationRequested)
                        {
                            return null;
                        }
                        return endpoint;
                    }
                    token.ThrowIfCancellationRequested();
                    if (deadline.IsCancellationRequested)
                    {
                        return null;
                    }
                    try
                    {
                        await Task.Delay(interval, deadline.Token);
                    }
                    catch (OperationCanceledException)
                    {
                        if (!deadline.IsCancellationRequested)
                        {
                            throw;
                        }
                        break;
                    }
                }
                token.ThrowIfCancellationRequested();
                return null;
            }
        }

        public static async Task<EndpointInfo> TryResolveAsync(CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            using (CancellationTokenSource attempt = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                int probeCount = Hosts.Length * Ports.Length * Schemes.Length;
                List<Task<EndpointInfo>> allProbes = new List<Task<EndpointInfo>>(probeCount);
                EndpointInfo selectedEndpoint = null;
                ExceptionDispatchInfo launchFailure = null;
                try
                {
                    foreach (string host in Hosts)
                    {
                        foreach (int port in Ports)
                        {
                            foreach (string scheme in Schemes)
                            {
                                Task<EndpointInfo> probe = ProbeOneAsync(scheme, host, port, attempt.Token);
                                allProbes.Add(probe);
                            }
                        }
                    }

                    foreach (Task<EndpointInfo> probe in allProbes)
                    {
                        EndpointInfo result = await probe;
                        if (result != null)
                        {
                            selectedEndpoint = result;
                            break;
                        }
                    }
                }
                catch (Exception exception)
                {
                    launchFailure = ExceptionDispatchInfo.Capture(exception);
                }
                attempt.Cancel();
                await Task.WhenAll(allProbes);
                token.ThrowIfCancellationRequested();
                if (launchFailure != null)
                {
                    launchFailure.Throw();
                }
                return selectedEndpoint;
            }
        }

        private static async Task<EndpointInfo> ProbeOneAsync(string discoveryScheme, string host, int discoveryPort, CancellationToken token)
        {
            try
            {
                string url = discoveryScheme + "://" + host + ":" + discoveryPort.ToString(CultureInfo.InvariantCulture) + "/";
                string json = await HttpProbe.GetStringAsync(url, DiscoveryProbeTimeout, token);
                return ParseEndpoint(json, host);
            }
            catch (OperationCanceledException)
            {
                return null;
            }
            catch
            {
                return null;
            }
        }

        private static EndpointInfo ParseEndpoint(string json, string discoveryHost)
        {
            if (string.IsNullOrWhiteSpace(json))
            {
                return null;
            }

            Dictionary<string, object> payload = Serializer.Deserialize<Dictionary<string, object>>(json);
            if (payload == null)
            {
                return null;
            }

            object portValue;
            object schemeValue;
            if (!payload.TryGetValue("port", out portValue) || !payload.TryGetValue("scheme", out schemeValue))
            {
                return null;
            }

            int port = Convert.ToInt32(portValue, CultureInfo.InvariantCulture);
            string scheme = Convert.ToString(schemeValue, CultureInfo.InvariantCulture);
            if (port <= 0 || port > 65535)
            {
                return null;
            }
            if (!string.Equals(scheme, "http", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(scheme, "https", StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }

            return new EndpointInfo(scheme, discoveryHost, port);
        }
    }
}
