// SoAI Windows launcher SplashMessage [SplashMessage.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace SoAILauncher
{
    internal sealed class SplashMessage
    {
        private const string KeyPrefix = "app.preloader.";

        private SplashMessage(string key, string parameterName, string parameterValue, string text)
        {
            Key = key;
            ParameterName = parameterName;
            ParameterValue = parameterValue;
            Text = text;
        }

        public string Key { get; private set; }
        public string ParameterName { get; private set; }
        public string ParameterValue { get; private set; }
        public string Text { get; private set; }

        public static SplashMessage Step(string name, string parameterName = null, string parameterValue = null)
        {
            return new SplashMessage(KeyPrefix + "steps." + name, parameterName, parameterValue, null);
        }

        public static SplashMessage Notice(string name)
        {
            return new SplashMessage(KeyPrefix + "notices." + name, null, null, null);
        }

        public static SplashMessage Failure(string name, string parameterName = null, string parameterValue = null)
        {
            return new SplashMessage(KeyPrefix + "failures." + name, parameterName, parameterValue, null);
        }

        public static SplashMessage Literal(string text)
        {
            return new SplashMessage(null, null, null, (text ?? string.Empty).Trim());
        }

        public static SplashMessage ServiceStep(string token)
        {
            switch (token)
            {
                case "preparing":
                case "securing":
                    return Step("preparing");
                case "waitingForStop":
                    return Step("waitingForStop");
                default:
                    return Step("starting");
            }
        }

        public bool SameAs(SplashMessage other)
        {
            return other != null
                && string.Equals(Key, other.Key, StringComparison.Ordinal)
                && string.Equals(ParameterName, other.ParameterName, StringComparison.Ordinal)
                && string.Equals(ParameterValue, other.ParameterValue, StringComparison.Ordinal)
                && string.Equals(Text, other.Text, StringComparison.Ordinal);
        }

        public Dictionary<string, object> ToState()
        {
            Dictionary<string, object> state = new Dictionary<string, object>();
            if (Key == null)
            {
                state["text"] = Text;
                return state;
            }
            state["key"] = Key;
            if (ParameterName != null)
            {
                Dictionary<string, object> parameters = new Dictionary<string, object>();
                parameters[ParameterName] = ParameterValue ?? string.Empty;
                state["parameters"] = parameters;
            }
            return state;
        }
    }

    internal sealed class SplashRotation : IDisposable
    {
        private const long IntervalMilliseconds = 5000;
        private static readonly string[] CalmPhrases = new string[] { "justAMoment", "gettingReady", "preparingWorkspace" };
        private static readonly string[] ClosingPhrases = new string[] { "almostReady", "justAMoment", "gettingReady", "preparingWorkspace", "finishingTouches" };
        private readonly Random random = new Random();
        private readonly List<string> pending = new List<string>();
        private readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
        private SplashMessage step;
        private string[] phrases;
        private bool returnsToStep;
        private string previous;

        public SplashRotation(Func<long?> captionVisibleSince, Func<long> now, Action rotated)
        {
            timer.Interval = 250;
            timer.Tick += delegate
            {
                if (Advance(captionVisibleSince(), now()))
                {
                    rotated();
                }
            };
        }

        public SplashMessage Current { get; private set; }

        public long ShownAt { get; private set; }

        public void Show(SplashMessage message, long now)
        {
            if (step != null && step.SameAs(message))
            {
                return;
            }
            step = message;
            Current = message;
            ShownAt = now;
            pending.Clear();
            previous = null;
            returnsToStep = message.SameAs(SplashMessage.Step("starting"));
            phrases = returnsToStep ? CalmPhrases : message.SameAs(SplashMessage.Step("opening")) ? ClosingPhrases : null;
        }

        public void Forget()
        {
            step = null;
        }

        public bool Advance(long? captionVisibleSince, long now)
        {
            if (phrases == null || !captionVisibleSince.HasValue || now - Math.Max(captionVisibleSince.Value, ShownAt) < IntervalMilliseconds)
            {
                return false;
            }
            Current = returnsToStep && !Current.SameAs(step) ? step : SplashMessage.Step("finishing." + NextPhrase());
            ShownAt = now;
            return true;
        }

        public void Start()
        {
            timer.Start();
        }

        public void Dispose()
        {
            timer.Dispose();
        }

        private string NextPhrase()
        {
            if (pending.Count == 0)
            {
                pending.AddRange(phrases);
                for (int index = pending.Count - 1; index > 0; index--)
                {
                    int pick = random.Next(index + 1);
                    string held = pending[index];
                    pending[index] = pending[pick];
                    pending[pick] = held;
                }
                if (pending.Count > 1 && string.Equals(pending[0], previous, StringComparison.Ordinal))
                {
                    pending.RemoveAt(0);
                    pending.Add(previous);
                }
            }
            previous = pending[0];
            pending.RemoveAt(0);
            return previous;
        }
    }

    internal sealed class SplashCatalog
    {
        public const string DefaultLanguage = "en";
        private static readonly Regex LanguageCode = new Regex("^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$");
        private static readonly string[] UntrackedLanguages = new string[] { "ar", "fa", "hi", "ja", "ko", "th", "zh" };
        private readonly Dictionary<string, object> messages;
        private readonly Dictionary<string, object> fallback;

        private SplashCatalog(string language, bool rightToLeft, Dictionary<string, object> messages, Dictionary<string, object> fallback)
        {
            Language = language;
            RightToLeft = rightToLeft;
            Tracked = Array.IndexOf(UntrackedLanguages, language.Split('-')[0]) < 0;
            this.messages = messages;
            this.fallback = fallback;
        }

        public string Language { get; private set; }
        public bool RightToLeft { get; private set; }
        public bool Tracked { get; private set; }

        public static bool IsLanguageCode(string value)
        {
            return value != null && value.Length <= 35 && LanguageCode.IsMatch(value);
        }

        public static SplashCatalog Load(string languageDirectory, string language)
        {
            string requested = IsLanguageCode(language) ? language : DefaultLanguage;
            bool rightToLeft;
            Dictionary<string, object> fallback = ReadMessages(languageDirectory, DefaultLanguage, out rightToLeft);
            if (string.Equals(requested, DefaultLanguage, StringComparison.Ordinal))
            {
                return new SplashCatalog(DefaultLanguage, rightToLeft, fallback, fallback);
            }
            Dictionary<string, object> messages = ReadMessages(languageDirectory, requested, out rightToLeft);
            return messages == null
                ? new SplashCatalog(DefaultLanguage, false, fallback, fallback)
                : new SplashCatalog(requested, rightToLeft, messages, fallback);
        }

        public string Caption(SplashMessage message)
        {
            CultureInfo culture;
            try
            {
                culture = CultureInfo.GetCultureInfo(Language);
            }
            catch (CultureNotFoundException)
            {
                culture = CultureInfo.InvariantCulture;
            }
            return Translate(message).ToUpper(culture);
        }

        public string Translate(SplashMessage message)
        {
            if (message == null)
            {
                return string.Empty;
            }
            if (message.Key == null)
            {
                return message.Text;
            }
            string template = Lookup(messages, message.Key) ?? Lookup(fallback, message.Key) ?? string.Empty;
            if (message.ParameterName == null)
            {
                return template;
            }
            string value = message.ParameterValue ?? string.Empty;
            return template.Replace("{" + message.ParameterName + "}", RightToLeft ? "\u2068" + value + "\u2069" : value);
        }

        private static string Lookup(Dictionary<string, object> root, string key)
        {
            object node = root;
            foreach (string segment in key.Split('.'))
            {
                Dictionary<string, object> branch = node as Dictionary<string, object>;
                if (branch == null || !branch.TryGetValue(segment, out node))
                {
                    return null;
                }
            }
            return node as string;
        }

        private static Dictionary<string, object> ReadMessages(string languageDirectory, string language, out bool rightToLeft)
        {
            rightToLeft = false;
            try
            {
                string path = Path.Combine(languageDirectory ?? string.Empty, language + ".json");
                if (!File.Exists(path))
                {
                    return null;
                }
                JavaScriptSerializer serializer = new JavaScriptSerializer();
                serializer.MaxJsonLength = int.MaxValue;
                Dictionary<string, object> document = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
                object meta;
                object translations;
                Dictionary<string, object> metadata = document.TryGetValue("meta", out meta) ? meta as Dictionary<string, object> : null;
                object direction;
                rightToLeft = metadata != null && metadata.TryGetValue("direction", out direction) && string.Equals(direction as string, "rtl", StringComparison.Ordinal);
                return document.TryGetValue("translations", out translations) ? translations as Dictionary<string, object> : null;
            }
            catch (Exception)
            {
                return null;
            }
        }
    }
}
