using System;
using System.Diagnostics;
using System.Security.Principal;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class SonataLongPathFix
{
    private const string RegistryPath = @"SYSTEM\CurrentControlSet\Control\FileSystem";
    private const string ValueName = "LongPathsEnabled";

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            if (args.Length > 0 && args[0] == "--check")
                return IsEnabled() ? 0 : 10;

            if (IsEnabled())
                return 0;

            if (!IsAdministrator())
            {
                DialogResult answer = MessageBox.Show(
                    "Windows long-path support is disabled on this computer. This may cause Sonata neural-voice installation to fail.\r\n\r\n" +
                    "Would you like Sonata Sherpa Voices to request administrator permission and enable long-path support now?",
                    "Sonata Sherpa Voices setup",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Warning);

                if (answer != DialogResult.Yes)
                    return 2;

                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = Application.ExecutablePath;
                startInfo.Arguments = "--elevated";
                startInfo.UseShellExecute = true;
                startInfo.Verb = "runas";
                Process process = Process.Start(startInfo);
                if (process != null)
                    process.WaitForExit();
                return process == null ? 3 : process.ExitCode;
            }

            using (RegistryKey key = Registry.LocalMachine.OpenSubKey(RegistryPath, true))
            {
                if (key == null)
                    throw new InvalidOperationException("The Windows FileSystem registry key could not be opened.");
                key.SetValue(ValueName, 1, RegistryValueKind.DWord);
            }

            if (!IsEnabled())
                throw new InvalidOperationException("Windows did not retain the long-path setting.");

            DialogResult restart = MessageBox.Show(
                "Windows long-path support is now enabled. Windows must be restarted before the change takes effect.\r\n\r\n" +
                "Would you like to restart the computer now?",
                "Restart Windows",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Information);
            if (restart == DialogResult.Yes)
            {
                ProcessStartInfo restartInfo = new ProcessStartInfo();
                restartInfo.FileName = Environment.ExpandEnvironmentVariables(@"%SystemRoot%\System32\shutdown.exe");
                restartInfo.Arguments = "/r /t 0";
                restartInfo.UseShellExecute = false;
                Process.Start(restartInfo);
            }
            return 0;
        }
        catch (System.ComponentModel.Win32Exception ex)
        {
            MessageBox.Show(
                ex.NativeErrorCode == 1223
                    ? "Administrator permission was cancelled. No system setting was changed."
                    : "Windows could not enable long-path support:\r\n\r\n" + ex.Message,
                "Sonata Sherpa Voices setup",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 4;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Windows could not enable long-path support:\r\n\r\n" + ex.Message,
                "Sonata Sherpa Voices setup",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 5;
        }
    }

    private static bool IsEnabled()
    {
        using (RegistryKey key = Registry.LocalMachine.OpenSubKey(RegistryPath, false))
        {
            if (key == null)
                return false;
            object value = key.GetValue(ValueName, 0);
            return Convert.ToInt32(value) == 1;
        }
    }

    private static bool IsAdministrator()
    {
        WindowsIdentity identity = WindowsIdentity.GetCurrent();
        WindowsPrincipal principal = new WindowsPrincipal(identity);
        return principal.IsInRole(WindowsBuiltInRole.Administrator);
    }
}
