// SoAI Windows launcher LauncherCommand [LauncherCommand.cs]
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0
using System;
using System.Collections.Generic;

namespace SoAILauncher
{
    internal static class LauncherCommand
    {
        private const string ElevatedConsoleHandoffArgument = "--soai-elevated-console-command";
        public const string AfterUpdateArgument = "--soai-after-update";

        public static string[] NormalizeCompleteInstallArguments(string[] args)
        {
            if (args == null || args.Length == 0 || args[0] != "--soai-complete-install")
            {
                return args;
            }
            List<string> arguments = new List<string>(args);
            arguments.RemoveAt(0);
            int commandIndex = -1;
            for (int index = 0; index < arguments.Count; index++)
            {
                string argument = arguments[index].ToLowerInvariant();
                if (argument == "--target" || argument == "-target" || argument == "--status-file" || argument == "-status-file")
                {
                    index++;
                    continue;
                }
                if (IsInstallCommand(argument))
                {
                    commandIndex = index;
                    break;
                }
            }
            string command = commandIndex < 0 ? "install" : arguments[commandIndex];
            if (commandIndex >= 0)
            {
                arguments.RemoveAt(commandIndex);
            }
            arguments.Insert(0, command);
            return arguments.ToArray();
        }

        public static bool IsAfterUpdateLaunch(string[] args)
        {
            return args != null && Array.Exists(args, delegate(string value) { return string.Equals(value, AfterUpdateArgument, StringComparison.Ordinal); });
        }

        public static string[] RemoveAfterUpdateArgument(string[] args)
        {
            return Array.FindAll(args ?? new string[0], delegate(string value) { return !string.Equals(value, AfterUpdateArgument, StringComparison.Ordinal); });
        }

        public static bool IsConsoleCommand(string[] args)
        {
            string first = FirstArgument(args);
            return IsInstallCommand(first)
                || IsPasswordResetCommand(args)
                || first == "status"
                || first == "--status"
                || first == "-status"
                || first == "stop"
                || first == "--stop"
                || first == "-stop"
                || first == "restart"
                || first == "--restart"
                || first == "-restart"
                || first == "version"
                || first == "--version"
                || first == "-version"
                || first == "help"
                || first == "--help"
                || first == "-help"
                || first == "-h";
        }

        public static bool IsInstallCommand(string[] args)
        {
            return IsInstallCommand(FirstArgument(args));
        }

        public static bool IsInstallDepsCommand(string[] args)
        {
            string first = FirstArgument(args);
            return first == "install-deps" || first == "--install-deps" || first == "-install-deps";
        }

        public static bool IsStopCommand(string[] args)
        {
            string first = FirstArgument(args);
            return first == "stop" || first == "--stop" || first == "-stop";
        }

        public static bool IsStatusOnlyCommand(string[] args)
        {
            bool status = false;
            foreach (string argument in args)
            {
                if (argument == "status" || argument == "--status" || argument == "-status") { status = true; }
                else if (argument != "verbose" && argument != "--verbose" && argument != "-verbose") { return false; }
            }
            return status;
        }

        public static bool IsPasswordResetCommand(string[] args)
        {
            string option = FirstArgument(args).Split('=')[0];
            return option == "reset-user-password" || option == "--reset-user-password" || option == "-reset-user-password";
        }

        public static bool RequiresAdministrator(string[] args)
        {
            string first = FirstArgument(args);
            return IsInstallCommand(first)
                || IsPasswordResetCommand(args)
                || first == "stop"
                || first == "--stop"
                || first == "-stop"
                || first == "restart"
                || first == "--restart"
                || first == "-restart";
        }

        public static bool IsElevatedConsoleHandoff(string[] args)
        {
            return args != null
                && args.Length > 1
                && string.Equals(args[0], ElevatedConsoleHandoffArgument, StringComparison.Ordinal);
        }

        public static string[] RemoveElevatedConsoleHandoff(string[] args)
        {
            string[] commandArguments = new string[args.Length - 1];
            Array.Copy(args, 1, commandArguments, 0, commandArguments.Length);
            return commandArguments;
        }

        public static string BuildElevatedConsoleHandoffArguments(string[] args)
        {
            return BackendProcess.Quote(ElevatedConsoleHandoffArgument)
                + BackendProcess.BuildArgumentString(args);
        }

        private static string FirstArgument(string[] args)
        {
            if (args == null || args.Length == 0)
            {
                return string.Empty;
            }
            return (args[0] ?? string.Empty).Trim().ToLowerInvariant();
        }

        private static bool IsInstallCommand(string first)
        {
            return first == "install"
                || first == "--install"
                || first == "-install"
                || first == "install-deps"
                || first == "--install-deps"
                || first == "-install-deps";
        }
    }
}
