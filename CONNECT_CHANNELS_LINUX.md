# Connect publishing accounts — Linux

## Administrator (once)

1. Keep your existing `chizzify.env` and configure `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET` in `python chizzify.py setup`.
2. Add `META_APP_ID` and `META_APP_SECRET` to `chizzify.env` if you want Facebook and Instagram sign-in. Configure your Meta app for Facebook Login with the correct permissions, allowed OAuth redirect URIs, and Live/app-review access for users beyond app roles.
3. Google OAuth clients must support loopback desktop redirects. Meta may require a public HTTPS redirect rather than a loopback callback; in that case the Meta sign-in command cannot be used until the app has a compliant redirect endpoint.

## Each connected account

Open a terminal in the Chizzify folder, activate the virtual environment if necessary, then run:

    python chizzify.py connect personal --platform youtube
    python chizzify.py connect ministry --platform meta
    python chizzify.py connect both_accounts --platform both

The browser opens for consent. Select a YouTube channel and/or Facebook Page; the linked eligible Instagram business account is offered automatically.

To reuse a profile without signing in again:

    python chizzify.py accounts list
    python chizzify.py accounts use personal

Then run Chizzify as before. Reauthorization is required if tokens are revoked, expired, or permissions change.

## Important limitations

- This is a local *publishing-profile connector*, not a hosted, isolated multi-user sign-in system.
- Google and Meta client configuration is performed once, but each account owner must consent to the requested publishing permissions.
- Facebook/Instagram access is limited to eligible managed Pages and linked professional Instagram accounts, subject to Meta app review and OAuth redirect requirements. Personal Facebook profiles cannot be treated as Pages.
- This release uses the existing `.local_accounts` profile storage and switches the active publishing destination in `chizzify.env`. Only one active profile is used by local scheduled jobs at a time; don't switch it during an upload.
- Profiles contain sensitive OAuth tokens; protect the Linux account and never share `.local_accounts` or `chizzify.env`.
- The distributed ZIP deliberately omits your existing credentials, tokens, local job history, videos and virtual environment. Copy its code into a backup of your *working* Chizzify directory so those stay intact.
- Live sign-in and posting require testing with your actual Google/Meta developer apps.
