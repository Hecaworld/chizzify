# Standalone authentication — 1.6 preview
No HecaWorld server is needed. Run `python chizzify.py setup` after installing dependencies. Keep your existing private configuration and profiles when upgrading; stop the scheduler first. Replace src/accounts.py and src/setup_keys.py, and optionally copy tests/test_standalone.py.

## Google (once per installation)
1. In https://console.cloud.google.com/ enable YouTube Data API v3, configure the OAuth consent screen, and create a Desktop app OAuth client.
2. Download its JSON. In Accounts & Channels > One-time developer OAuth setup, import the JSON. Do not commit it. An API key is optional for public-data features, not authenticated uploads.
3. Connect Google / YouTube, approve permissions and select the channel. Save a named profile for a new destination. Reconnecting the same active channel updates it automatically.
4. External Testing apps requesting YouTube scopes have seven-day refresh tokens. Move to production as appropriate; verification and YouTube upload audit requirements may still apply. Reconnect after changing status.

## Meta (once per installation)
1. Create an appropriate Meta developer app at https://developers.facebook.com/apps/ and configure Facebook Login for your own account. Add yourself as an app role/tester as applicable.
2. Register the exact callback displayed in Accounts & Channels if accepted by Meta. The default is http://localhost:8765/oauth/meta; the setup server can select another port if occupied. If Meta rejects local HTTP for your app configuration, this direct flow is blocked until an approved callback solution is configured. The existing Advanced Meta setup offers manual token configuration as a fallback, not equivalent to browser login.
3. Save App ID and App Secret in One-time developer OAuth setup. Connect Facebook / Instagram, grant Page and Instagram permissions, choose a Page. Instagram requires an eligible professional account linked to that Page. Save a profile for a new Page; reconnecting the same active Page updates its tokens.
4. Meta permissions, app roles and review requirements depend on app configuration. Tokens can be revoked; reconnect when necessary.

## Testing and limitations
This preview changes the Studio browser flow, not the separate terminal OAuth workflow. No live provider login or upload has been verified. Credentials are local files with restrictive permissions, not encrypted vault storage. Existing advanced Meta token wizard remains available. A new destination must be saved as a profile before scheduled jobs use it. Do not commit env files, profiles, tokens or virtual environments. Test with `python -m unittest discover -s tests -p 'test_standalone.py'`.
