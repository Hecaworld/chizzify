# Chizzify Automatic Startup

Chizzify supports automatic scheduling on Linux, macOS
and Windows without requiring its dashboard to remain open.

The computer must be running, the installation must be
accessible, and publishing requires network connectivity.

## Linux

1. Open Schedule in the dashboard.
2. Save the desired posting schedule.
3. Choose a unique timer suffix.
4. Install the timer.
5. Enable automatic boot startup.
6. Authorize user lingering if requested by Linux.
7. Check the timer status.

## Windows

The normal installation creates a login-triggered task.

For before-login operation:

1. Disable automatic startup in Chizzify.
2. Export the Windows boot configuration for reference.
3. Open Windows Task Scheduler.
4. Locate this installation's existing Chizzify task.
5. Open its Properties. Do not create a second task.
6. Keep the original user account.
7. Select Run whether user is logged on or not.
8. Leave Run with highest privileges unchecked.
9. Leave Do not store password unchecked.
10. Replace the login trigger with an At startup trigger.
11. Repeat every five minutes, indefinitely.
12. Preserve the existing executable, arguments,
    working directory and overlap protection.
13. Save and authorize using the Windows credential prompt.
14. Return to Chizzify and enable automatic startup.
15. Check that the reported startup mode is boot.

Windows account policy may restrict background logon.
Chizzify does not collect or store Windows passwords.

## macOS

The normal installation creates a login LaunchAgent.

Before-login operation requires administrator installation
of the exported LaunchDaemon.

1. Install the normal Chizzify scheduler.
2. Disable automatic startup in Chizzify.
3. Export the macOS boot configuration.
4. Have a trusted administrator inspect the exported plist.
5. Confirm UserName is the intended regular user,
   never root, and all paths match the installation.
6. Have the administrator install the reviewed definition
   in /Library/LaunchDaemons using its exported label.
7. The installed plist must be owned by root:wheel,
   must not be a symbolic link, and must not be writable
   by group or other users.
8. Have the administrator enable and bootstrap the
   system LaunchDaemon using native launchctl controls.
9. Keep the original login LaunchAgent disabled.
10. Return to Chizzify and enable automatic startup.
11. Check that the reported startup mode is boot.

Never execute Chizzify or its Python environment as root.

Disabling scheduling in Chizzify suspends new scheduled
jobs. An administrator-installed LaunchDaemon remains
registered until an administrator disables or removes it.

Before removing or relocating Chizzify, have the
administrator unload and remove its verified LaunchDaemon.

FileVault, protected directories, unavailable user files,
network restrictions and account policies can prevent
before-login operation.

## Verification and limitations

A verified configuration is not proof of successful
execution after a real reboot.

Native Windows and macOS reboot validation is pending.
The cross-platform automated tests validate selected
configuration and scheduling behavior.

Suspension preserves schedules and publishing accounts.
An already admitted job may finish normally.

Manual creation and publishing remain available.
