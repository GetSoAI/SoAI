// SoAI Windows launcher HttpProbe [HttpProbe.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace SoAILauncher
{
    internal static class HttpProbe
    {
        public static Task<string> GetStringAsync(string url, TimeSpan timeout, CancellationToken token)
        {
            return ExecuteAsync(url, timeout, token, ReadSuccessfulBodyAsync);
        }

        public static Task<int> GetStatusCodeAsync(string url, TimeSpan timeout, CancellationToken token)
        {
            return ExecuteAsync(url, timeout, token, ReadStatusCode);
        }

        private static async Task<T> ExecuteAsync<T>(string url, TimeSpan timeout, CancellationToken token, Func<HttpWebResponse, Task<T>> readResponse)
        {
            token.ThrowIfCancellationRequested();
            if (timeout <= TimeSpan.Zero)
            {
                throw new TimeoutException("The local SoAI probe had no remaining time.");
            }
            HttpWebRequest request = CreateRequest(url, timeout);
            using (CancellationTokenSource timed = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                timed.CancelAfter(timeout);
                using (timed.Token.Register(delegate { request.Abort(); }))
                {
                    try
                    {
                        using (HttpWebResponse response = await ReceiveResponseAsync(request))
                        {
                            T result = await readResponse(response);
                            timed.Token.ThrowIfCancellationRequested();
                            return result;
                        }
                    }
                    catch (Exception exception)
                    {
                        if (token.IsCancellationRequested)
                        {
                            throw new OperationCanceledException(token);
                        }
                        if (timed.IsCancellationRequested)
                        {
                            throw new TimeoutException("The local SoAI probe did not finish in time.", exception);
                        }
                        throw;
                    }
                }
            }
        }

        private static async Task<HttpWebResponse> ReceiveResponseAsync(HttpWebRequest request)
        {
            try
            {
                return (HttpWebResponse)await request.GetResponseAsync();
            }
            catch (WebException exception)
            {
                HttpWebResponse response = exception.Response as HttpWebResponse;
                if (exception.Status == WebExceptionStatus.ProtocolError && response != null)
                {
                    return response;
                }
                if (exception.Response != null)
                {
                    exception.Response.Dispose();
                }
                throw;
            }
        }

        private static async Task<string> ReadSuccessfulBodyAsync(HttpWebResponse response)
        {
            if (response.StatusCode != HttpStatusCode.OK)
            {
                return null;
            }
            using (Stream stream = response.GetResponseStream())
            using (StreamReader reader = new StreamReader(stream ?? Stream.Null, Encoding.UTF8))
            {
                return await reader.ReadToEndAsync();
            }
        }

        private static Task<int> ReadStatusCode(HttpWebResponse response)
        {
            return Task.FromResult((int)response.StatusCode);
        }

        private static HttpWebRequest CreateRequest(string url, TimeSpan timeout)
        {
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
            Uri requestUri = request.RequestUri;
            int timeoutMs = (int)Math.Ceiling(timeout.TotalMilliseconds);
            request.Method = "GET";
            request.Accept = "application/json,*/*";
            request.Timeout = timeoutMs;
            request.ReadWriteTimeout = timeoutMs;
            request.KeepAlive = false;
            request.AllowAutoRedirect = false;
            request.ServerCertificateValidationCallback = delegate(object sender, X509Certificate certificate, X509Chain chain, SslPolicyErrors sslPolicyErrors)
            {
                return LoopbackCertificatePolicy.AcceptsCertificate(requestUri, sslPolicyErrors);
            };
            if (LoopbackCertificatePolicy.IsLoopbackUri(requestUri.AbsoluteUri))
            {
                request.Proxy = null;
            }
            return request;
        }
    }
}
