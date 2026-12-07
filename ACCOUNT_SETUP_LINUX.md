# Chizzify 1.5 — local publishing profiles (Linux)

This is an incremental patch, not yet a complete multi-user OAuth login portal.

1. Back up your existing Chizzify directory.
2. Extract this patch into its parent directory, merging `chizzify-1.5/` with your existing project. Do not delete your existing `chizzify.env`, videos, or virtual environment.
3. From the project folder run `python chizzify.py setup`. Connect Google/YouTube with the updated upload + read-only permissions. The OAuth application credentials are configured by the application owner, not individual users. Connect a Facebook Page through the existing Meta setup wizard (which currently uses a token exchange, not a Facebook Login popup).
4. Run `python chizzify.py accounts save personal` to choose a YouTube channel and save the current connected credentials as a profile. Repeat setup and save for another account if desired.
5. Run `python chizzify.py accounts list` and `python chizzify.py accounts use personal` to switch profiles. Existing upload and scheduler commands use the selected profile.
6. `python chizzify.py accounts channels` displays the channels available to the currently connected Google identity.

## Limitations and safety
- Facebook Page selection remains in the existing Meta setup wizard; there is no new Facebook OAuth popup in this patch.
- Google grants access to one channel identity per OAuth session; selecting among channels is limited to what that token can access. Reconnect to change Google identity.
- This is single-computer profile switching, not isolated simultaneous users or a web authentication system.
- Local profile JSON files and `chizzify.env` contain live credentials. They are permission-restricted to the Linux user, **not encrypted at rest**. Do not share them or commit them to source control. Keep the computer account secure.
- Existing env files are rewritten when switching profiles; stop active jobs before switching. Timer jobs will use the most recently selected profile.
- The patch has been syntax checked but not live-tested with Google/Meta credentials.
- To deploy online, replace this with per-user authenticated server-side encrypted token storage, CSRF-protected OAuth callbacks, user-owned job queues, and proper session management.
