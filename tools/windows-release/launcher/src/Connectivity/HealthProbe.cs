// SoAI Windows launcher HealthProbe [HealthProbe.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal static class HealthProbe
    {
        private static readonly TimeSpan ProbeTimeout = TimeSpan.FromMilliseconds(900);

        public static async Task<bool> WaitForReadyAsync(EndpointInfo endpoint, TimeSpan interval, TimeSpan total, CancellationToken token)
        {
            Stopwatch elapsed = Stopwatch.StartNew();
            while (true)
            {
                token.ThrowIfCancellationRequested();
                TimeSpan remaining = total - elapsed.Elapsed;
                if (remaining <= TimeSpan.Zero)
                {
                    return false;
                }
                if (await IsReadyWithinAsync(endpoint, remaining < ProbeTimeout ? remaining : ProbeTimeout, token))
                {
                    return true;
                }
                remaining = total - elapsed.Elapsed;
                if (remaining <= TimeSpan.Zero)
                {
                    return false;
                }
                await Task.Delay(remaining < interval ? remaining : interval, token);
            }
        }

        public static Task<bool> IsReadyAsync(EndpointInfo endpoint, CancellationToken token)
        {
            return IsReadyWithinAsync(endpoint, ProbeTimeout, token);
        }

        private static async Task<bool> IsReadyWithinAsync(EndpointInfo endpoint, TimeSpan timeout, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            if (endpoint == null)
            {
                return false;
            }

            try
            {
                int statusCode = await HttpProbe.GetStatusCodeAsync(endpoint.HealthUrl, timeout, token);
                return statusCode == 200;
            }
            catch (OperationCanceledException)
            {
                token.ThrowIfCancellationRequested();
                return false;
            }
            catch (Exception)
            {
                return false;
            }
        }
    }
}
