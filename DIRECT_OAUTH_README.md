# Chizzify 1.5 Community Edition — Accounts & Channels

Open Studio with `bash "Start Chizzify.sh"` on Linux, then choose **Manage Accounts & Channels**.

## Once per GitHub installation
- Configure your own Google Desktop OAuth client through the YouTube developer setup tab; save client ID and secret. Google OAuth callback is local loopback.
- Configure your own Meta app, enable Facebook Login and required Page/Instagram permissions. Under **Accounts & Channels → First-time developer OAuth setup**, enter the Meta App ID and secret once. Configure Meta's allowed redirect URL to match `http://localhost:<local-port>/oauth/meta` if your Meta app allows this. Meta may require an HTTPS callback or approved domain: in that case browser-based Meta OAuth cannot complete on a plain localhost setup until an approved redirect is configured.
- Keep `chizzify.env` and `.local_accounts/` private and out of GitHub. Never commit client secrets or tokens.

## Everyday account switching
- Click **Connect Google / YouTube** to sign in with Google and select a channel.
- Click **Connect Facebook / Instagram** to authorize Meta and select a Page / linked Instagram account.
- Save the current combination under a profile name. Repeat to connect other accounts.
- Click **Use this profile** to change publishing destination. This changes publishing credentials only, not schedules or timers.
- Disconnecting a saved profile deletes its local saved profile; revoke access separately with the provider.

## Important limitations
- Browser-based Meta authorization requires Meta app permissions, Facebook Login configuration, and an accepted redirect URI. Live Meta OAuth was not validated in this build.
- A Google refresh token may expire or be revoked; reconnect when needed.
- This is a local, single-computer application, not Chizzify 2.0 multiuser hosted OAuth.
- Your existing local secrets, schedules, and timer configuration are intentionally NOT included in this community ZIP. Back up and copy them from your existing working installation if needed.
