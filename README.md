# Chizzify AI v1.7

## Chizzify AI v1.7.0

**Multi-Account Standalone Edition**

Includes multi-account publishing, secure publication
recovery, duplicate protection and improved video rendering.

Runs locally without mandatory web hosting or cloud storage.

Validated with 476 automated tests.

See [Release Notes](RELEASE_NOTES.md) for installation
validation, known limitations and release details.

**Known issue:** Instagram direct uploads may intermittently
fail. YouTube and Facebook can continue independently.

AI-assisted video creation, automation and social media publishing.

Developed by HecaWorld unLTD Inc., Canada — https://hecaworld.com

## Overview and new features

Chizzify combines script and topic generation, stock media, narration, captions, rendering, scheduling and publishing in a locally operated application. Version 1.7 introduces multiple saved YouTube, Facebook and Instagram profiles, individual and simultaneous activation, bulk removal with confirmation, and an updated account interface. Standalone OAuth configuration includes Meta App ID and App Secret persistence. Platform permissions and developer application approval still apply; connecting an account does not establish successful publishing.

## Install from GitHub

The repository is private; authorized users must authenticate first.

```bash
git clone https://github.com/Hecaworld/chizzify.git
cd chizzify
```

On Linux run `bash "Start Chizzify.sh"`. On Windows open `Start Chizzify.bat`; on macOS open `Start Chizzify.command`. Native Windows and macOS operation remains unverified for v1.7.

Use `chizzify.env.example` as a configuration reference. Keep real credentials in `chizzify.env` and `.local_accounts/` locally. Supply your own appropriately licensed music. The installer is intended to download the caption font; fresh-clone verification is pending.

## Detailed operating guide

The following guide preserves earlier installer and scheduler behavior as documented for v1.5b. Legacy timer names are intentionally retained; current behavior, including multi-account completion semantics and default topic creation, must be verified before release. `START_HERE.html` may still display earlier version information.

## Start

Clone the repository or extract the source ZIP fully, then open:

- Windows: **Start Chizzify.bat**
- macOS: **Start Chizzify.command**
- Linux: **Start Chizzify.sh** (allow execution and choose Run in Terminal if your file manager requires it).

The native launcher offers to install missing Python. Windows uses a checksum- and publisher-verified Python.org installer in this folder; macOS uses Python’s verified native package and asks for administrator approval; Linux uses its configured apt/dnf/pacman/zypper package manager with your approval. A supported existing 64-bit Python 3.10+ is reused. No copied terminal commands are needed on the normal supported path.

The **first browser page has no third-party Python dependencies**. Choose the detected OS and click **Install missing components & test**. It installs private FFmpeg/ffprobe if needed, Python dependencies, settings and a caption font, then renders a real two-second video/audio/subtitle sample. It verifies downloaded binary checksums, required features and final readiness. Individual install, recheck and force-reinstall repair buttons are available. It does not mark installation successful when required checks fail.

Click **Continue to accounts & channel setup** when ready. The next page opens **Setup progress**, with links and recorded checks for keys, channel sign-in, niches/direction, appearance, generation, YouTube upload and scheduling. A header link returns to system installation and repair. Account creation, passwords, API keys, service charges, permissions and any platform review remain the user's responsibility; they cannot be bypassed by the installer. Optional Kokoro remains optional and is not required by the standard online-voice workflow.

The launcher stays open while setup is in use. The system installer starts and tracks its own account-setup child; closing the launcher stops those setup pages, not installed OS timers. Let any installation or generation job finish before closing it. Repair refuses active jobs or enabled schedules and never stops another timer. Reopening the launcher rechecks existing components rather than requiring a new installation.

## Setup page

The **Setup progress** tab guides these steps and records evidence from saved settings and completed jobs. Example placeholder keys are never counted as connected accounts.

1. **Gemini and Pexels:** save and check your keys.
2. **YouTube:** connect your channel; start with private videos. The API key for trends and the OAuth login for uploads serve different purposes.
3. **Topics:** choose a niche and supply creative direction. Add your list, one topic per line, to the series queue. Set the trending niche separately.
4. **Look and sound:** choose captions, font, voice/music mix and preview.
5. **Create a video:** generate a local Short, Long, or both; inspect them before ticking Upload.
6. **Schedule:** save posting times. Save the detected OS and timer suffix. Click **Install and start timer**, then **Check timer**. **Check saved schedule now** checks due saved times; it is not a force-post button. Due jobs may upload immediately.

## Timer isolation

Default names:

| OS | Timer name |
|---|---|
| Windows | `Chizzify tick_1.5` |
| macOS | `com.chizzify.tick_1.5` |
| Linux | `chizzify-tick_1.5.timer` (with matching `.service`) |

Choose a suffix such as `1.5_electronics` for another channel. Only letters, digits, dots, underscores and hyphens are allowed. Settings are saved to `timer.json`. A per-user ownership record prevents a second folder claiming the same name. An existing OS timer with that name is refused; no force-replacement or old-timer disabling is performed. `--disable-old` is no longer supported.

The remove button removes only this folder's owned timer, and only after you click it. To rename it: remove its owned timer, save the new suffix, and install again. Repeated Install clicks check the owned timer rather than replace it. Keep the application folder at the same path while its timer is installed. Remove its timer before moving it.

Keep the computer awake and online. Windows/macOS timers need your signed-in session; Linux requires systemd user services. No automatic cron fallback is installed. Closing the setup page does not stop a successfully installed OS timer. Stopping the setup process during a browser-started action can interrupt that action; wait for its result first.

## Completion and publishing

YouTube is the principal destination. For queued series posts, successful upload of the long YouTube video completes the topic; a failed YouTube teaser or FB/IG post is retained in the results and does not trigger another upload of the completed main video. Successful standalone YouTube shorts complete their queue topic even if secondary social posts fail. This preserves the existing queued completion policy.

For a manual job, requested YouTube outputs determine upload-step success when YouTube is selected. Secondary failures are reported without failing the completed YouTube job. If YouTube is not selected, the selected social outputs determine upload-step success. A failed principal upload is reported as a failed job. There is no automatic secondary-platform retry. Review `logs/social_posts.log`, per-job `jobs/<id>/log.txt` and the setup page results. Facebook and Instagram are public when posted; YouTube's private setting does not apply to them.

## Niches and multiple channels

Built-in niches: Christian faith (default), Christian apologetics, Sports, Politics, Electronics & technology, and Other. Other requires at least 20 characters of direction. Optional direction applies to every niche. Niche and direction are saved per topic and queue. The same topic in two queues can use different directions. Existing legacy unscoped metadata remains readable. Appending duplicates leaves their existing direction intact; replace the list to assign a different direction to its existing topics. Changing the trending default affects newly discovered topics, not already queued topics.

Electronics uses topic-relevant visual prompts and electronics tags rather than Biblical scenery and tags. AI-generated content still needs human review; current specifications or news are not verified by a live fact-checking system. This produces narrated videos with generated/stock imagery, not exact animated circuit simulations.

For another channel extract a fresh copy to a separate folder, connect its own accounts, choose its niche, replace the default Bible topic list, and use a different timer suffix. New installations use their own `chizzify.env` on every OS. The installer copies a legacy `~/.chizzify.env` into the project if present, so review and replace inherited channel credentials. Scripts retain the legacy fallback only when no project settings file exists. Environment-variable overrides still take precedence.

## Quota estimates

Uploads and searches are tracked in separate daily buckets (default 100 each); other calls use a separate 10,000-unit default. Configure limits only to match Google Cloud Console using `YOUTUBE_UPLOAD_LIMIT`, `YOUTUBE_SEARCH_LIMIT`, and `YOUTUBE_DAILY_QUOTA`. The UI distinguishes uploads from searches. Counts are local estimates, not a promise or project-wide quota enforcement: other folders/apps, diagnostic calls and some retry behavior can consume additional quota. Google Cloud Console is authoritative. Old same-day records are migrated from the retained request log; older logs may be incomplete.

Reference: https://developers.google.com/youtube/v3/determine_quota_cost

## Optional command-line tools

Use `python3` below (or `py -3` on Windows):

```text
python3 chizzify.py setup
python3 chizzify.py doctor
python3 chizzify.py schedule
python3 chizzify.py test "Why capacitors store energy"
python3 chizzify.py install-timer --suffix 1.5_electronics
python3 chizzify.py install-timer --status
python3 chizzify.py install-timer --remove
```

For an electronics test, first save that topic in the series list with the Electronics niche, or use Create a video and select the niche there. A command-line topic alone does not select a new niche.

## Validation and limitations

See **RELEASE_NOTES.md** for historical automated checks and remaining real-machine/account validation. Tests: `python3 -m unittest discover -s tests -v` using the installed project environment. In v1.5b, a clean Linux installation, real local media test and account-page handoff passed. Native Windows/macOS installation, their OS timer registration and real account uploads still require target-system validation. API sign-in, account permissions, model availability, network access and platform processing remain prerequisites.

## Proposed roadmap

Version-aware updates, rollback, publishing analytics and broader platform validation are proposed, not shipped features.

## Ownership

Copyright (c) 2026 HecaWorld unLTD Inc. Third-party components retain their respective licenses. Distribution terms remain subject to the owner’s approval.

## Software License

Copyright © 2026 HecaWorld unLTD Inc., Canada.
All rights reserved.

Chizzify AI is publicly distributed under the
[HecaWorld Proprietary Software License v1.0](LICENSE).

The source code is available for inspection and authorized
use. Chizzify AI is source-available proprietary software,
not open-source software.

Personal, educational and internal business use are
permitted without software licensing fees. Users may
monetize their generated content, subject to applicable
third-party rights and platform terms.

Redistribution, white-label deployment and hosted
commercial software services require written permission
from HecaWorld.

Third-party components retain their respective licenses.

Commercial licensing and permissions:
https://hecaworld.com

## Automatic Startup (v1.7.2)

Chizzify AI can run automatically in the background
without an open browser or terminal.

### Linux setup

1. Open the Chizzify dashboard.
2. Navigate to the Schedule tab.
3. Configure and save your posting schedule.
4. Save a unique timer suffix.
5. Click Install and start timer.
6. Click Enable boot startup.
7. Confirm and review the startup status.

Linux user lingering allows Chizzify to start before
desktop login. The scheduler checks saved schedules
approximately every five minutes when idle.

### Command-line controls

Check startup status:

    ./venv/bin/python chizzify.py install-timer --status

Enable boot startup:

    ./venv/bin/python chizzify.py install-timer --enable-boot

Disable startup:

    ./venv/bin/python chizzify.py install-timer --disable-boot

If permission to enable lingering is denied, an
authorized administrator can execute:

    sudo loginctl enable-linger "$(id -un)"

Then retry the Enable boot startup operation.

### Startup safeguards

- Only verified folder-owned timers are managed.
- Other installations' timers are protected.
- Startup activation requires explicit user action.
- Enabling startup may execute due saved jobs.
- Disabling startup preserves schedules and accounts.
- An already running job may finish normally.
- User lingering is preserved when startup is disabled.
- No saved schedule means no automatic posting.

The computer must be powered on, awake and online.

Explicit pre-login startup controls support Linux only.
Windows and macOS retain their existing scheduling
mechanisms, which have not been natively validated.

## Cross-platform startup guide

See [STARTUP.md](STARTUP.md) for Linux, macOS and Windows automatic startup and native boot authorization.
