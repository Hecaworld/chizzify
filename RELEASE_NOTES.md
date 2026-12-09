## v1.7.4 - Automatic Startup Reliability Update

### Linux startup corrections

- Corrected systemd WorkingDirectory syntax.
- Preserved executable and argument quoting.
- Validated installation paths containing spaces and percentage signs.
- Added automatic repair of recognized legacy timer configurations.
- Preserved timer ownership and native configuration safeguards.
- Reloaded systemd before automatic startup activation.
- Improved startup verification and failure diagnostics.
- Kept scheduled publishing suspended until activation is verified.

### Chizzify Studio

- Distinguished intentionally suspended scheduling from unexpected inactivity.
- Updated cross-platform automatic startup instructions.
- Existing users can attempt legacy timer recovery through Enable boot startup.

### Regression protection

- Added native systemd parser validation.
- Added legacy timer migration and ownership protection tests.
- Added Studio suspension status tests.
- Extended GitHub startup validation across Linux, Windows and macOS.

### Validation and limitations

- 620 Python regression tests passed locally.
- Three additional native systemd parser tests passed locally.
- 23 browser recovery regression tests passed locally.
- Production timer migration and physical reboot verification remain pending.
- Native Windows and macOS before-login operation requires OS authorization.
- Intermittent Instagram processing failures remain a known limitation.

## v1.7.3 - Cross-Platform Automatic Startup

### Features

- Automatic scheduling on Linux, macOS and Windows.
- Linux boot startup through systemd user lingering.
- Windows login startup and native boot authorization.
- macOS login startup and administrator-authorized
  LaunchDaemon integration.
- Unified startup controls and scheduling suspension.
- Installation ownership verification.
- Verified legacy scheduler adoption.
- Protection against overlapping scheduled runs.
- Cross-platform startup configuration tests.
- Native authorization instructions in STARTUP.md.

### Validation

- 606 Python regression tests passed.
- 23 browser regression tests passed.
- Selected startup tests passed on Linux, macOS
  and Windows through GitHub Actions.

### Known limitations

- Native Windows and macOS reboot testing remains pending.
- Before-login operation requires native OS authorization.
- macOS system daemon installation and removal require
  administrator intervention.
- Suspending scheduling does not unregister a macOS
  system LaunchDaemon.
- Existing browser tests do not specifically exercise
  the new native boot authorization workflow.
- Instagram publishing may experience intermittent
  remote processing failures.

No external hosting is required.
Chizzify does not collect operating-system passwords.

# Chizzify AI — Release notes

## Chizzify AI v1.7.2 - Automatic Startup Update

### New features

- Automatic Linux background startup before login.
- Dashboard enable, disable and refresh controls.
- Folder-specific timer ownership protection.
- Startup mode and lingering status reporting.
- Explicit startup confirmation dialogs.
- Command-line startup controls.
- Preservation of schedules and account settings.
- Updated onboarding instructions.

### Validation

- 465 Python automated tests passed.
- 23 existing browser regression tests passed.
- Total: 488 passing automated tests.
- 12 new permanent startup regression tests.
- Manual dashboard status and refresh validation.
- Production scheduler remained active and enabled.

### Known limitations

- Actual reboot-cycle execution remains unverified.
- OS permission handling was tested using simulations.
- Owned-timer browser interactions remain unverified.
- Explicit pre-login startup controls support Linux only.
- Damaged timer ownership may require manual recovery.
- Intermittent Instagram native upload failures remain
  an existing known limitation.

### Distribution

Chizzify remains standalone and source-available under
the HecaWorld unLTD Inc. proprietary software licence.
No mandatory hosting service is introduced.

## Chizzify AI v1.7.0

### Multi-Account Standalone Edition

Chizzify AI is a standalone AI-assisted video creation,
scheduling and social media publishing application.

No HecaWorld web hosting, external media hosting server,
or mandatory cloud storage is required.

Users clone the repository, install the dependencies,
configure their own API credentials and connect their
supported social media accounts locally.

### Release highlights

- Multiple YouTube, Facebook and Instagram destinations.
- Independent destination enable and disable controls.
- Persistent local account profiles.
- Local browser-based configuration dashboard.
- Secure Recovery Center for publication inspection,
  controlled recovery and reconciliation.
- Duplicate publication protection.
- Durable publication checkpoints and concurrency locks.
- Explicit approval before controlled recovery publication.
- Improved Instagram upload response validation.
- Restricted upload endpoints and redirect protection.
- Improved video rendering compatibility.
- AAC LC audio at 48 kHz with stereo output.
- MP4 fast-start optimization.
- Portrait and landscape rendering regression coverage.
- Existing scheduling and automated generation workflows.

### Release validation

- 453 Python automated tests passed.
- 23 browser automated tests passed.
- 476 automated tests passed in total.
- Dependency and source compilation checks passed.
- Clean installation validated on Linux Mint.
- Live video generation and playback validated.
- Live YouTube and Facebook publishing validated.
- Instagram publishing has succeeded in previous tests,
  but intermittent upload failures remain unresolved.

### Known limitations

Instagram direct binary uploads may intermittently return
HTTP 400 with ProcessingFailedError, including for videos
that pass local encoding and playback validation.

This release does not claim to resolve that remote upload
failure. The underlying cause remains unconfirmed.

Failed or ambiguous publication attempts must be inspected
before recovery. Do not delete recovery records or blindly
repeat uploads, as this may result in duplicate publication.

Users can disable Instagram destinations while continuing
to use other configured platforms.

The Recovery Center does not guarantee that a failed
remote upload can be recovered.

Windows and macOS installation and scheduling support
have not been independently validated on native systems.

Platform API access remains subject to provider permissions,
OAuth configuration, account eligibility, quotas and policies.

### Security and local data

Never commit real API credentials, OAuth tokens,
local account profiles, generated videos, recovery records,
diagnostic records or private configuration files.

Configure credentials locally using the supplied setup tools
and environment template.

The release passed preliminary credential-pattern and
protected-file checks. These checks are not a comprehensive
independent security audit.

### Updating an existing installation

Back up local configuration and account data before updating.

Preserve the existing environment file, local account store,
publication recovery records and generated media.

Do not replace an existing installation with a fresh clone
without first preserving its local configuration.

Follow the repository installation and update instructions.

### Distribution

Chizzify AI is distributed through its GitHub repository.
Public distribution is governed by the HecaWorld Proprietary Software License.

Third-party dependencies and media assets remain subject
to their respective licenses. See LICENSE for the applicable proprietary software terms.

## v1.7 — Multi-account standalone edition (December 7, 2026)

Source uploaded to the private GitHub repository; formal release pending.

- Multiple saved YouTube, Facebook and Instagram profiles, independent activation and bulk removal with confirmation.
- Redesigned account interface and Meta developer credential persistence.
- Configuration template expanded to 31 parameters; local secrets, backups, runtime files and downloadable fonts excluded from Git.

### Validation status

Local account management has received user testing. Initial GitHub push succeeded. Preliminary credential pattern scans returned no matches; this is not a comprehensive audit. Fresh-clone installation, current regression tests, default settings, font downloads, per-platform publishing and native Windows/macOS validation remain outstanding.

## v1.6 — Standalone preview

Introduced the standalone authentication workflow.

## Historical v1.5b notes

The following results apply to the earlier release only, not v1.7.

# Chizzify 1.5 — iteration b

Complete source package: **chizzify-1.5b.zip**. The inner folder remains **chizzify-1.5**. All original application files are included, together with the new installer and tests.

## End-to-end guided setup

1. Open the OS launcher. It detects usable Python and offers a native installation if it is missing. No prerequisite commands need to be copied.
2. A standard-library-only browser server opens before Chizzify's third-party packages exist.
3. **Install missing components & test** installs private FFmpeg/ffprobe if required, application packages, settings and the caption font when available, then renders a real sample with video, audio and captions.
4. **Continue to accounts & channel setup** starts a tracked setup-page process and opens it only after that exact child reports its bound local URL.
5. **Setup progress** links each remaining step: keys, intended YouTube channel, niches/topic direction, appearance, real content generation, YouTube test upload, and named timer scheduling. It records saved configuration and actual job results rather than claiming that credentials alone prove uploads work.
6. System installation/recheck/individual package and media installation/force-reinstall repair remain available through the installer link. Repairs refuse active jobs or enabled schedules, close only this launcher's tracked setup-page child, and leave OS timers alone.

Account creation, native administrator/security approval, API keys, sign-ins, service charges and platform permissions/review still require the user. No account password is requested by the local page. An OS launcher must run first because an ordinary static browser page cannot install Python or execute native programs by itself.

## Platform implementation

- **Windows 10/11, 64-bit Intel/AMD or ARM64:** PowerShell launcher reuses supported Python, otherwise downloads Python 3.14.10 from python.org, verifies its published SHA-256 and Authenticode publisher, then installs it in this folder without changing the global PATH or installing another launcher. Private FFmpeg builds come from BtbN.
- **macOS, Intel/Apple Silicon:** launcher reuses supported Python or downloads Python.org's universal package, checks SHA-256 and publisher signature, then runs Apple's native installer with administrator approval and certificate setup. No Homebrew is required. Portable FFmpeg/ffprobe come from OSXExperts, verified against published executable SHA-256 values.
- **GNU/Linux, 64-bit Intel/AMD or ARM64:** launcher can install missing Python/venv/pip through apt, dnf, pacman or zypper with user approval. Private FFmpeg/ffprobe come from BtbN and require a compatible glibc system. Modern distribution repositories must provide Python 3.10+. Alpine/musl, 32-bit systems and obsolete distributions are outside the automatic installer’s supported path.
- Compatible existing FFmpeg is reused on every platform. Downloaded tools must contain the required subtitle filter, H.264 encoder and MP3 encoder and run successfully before they are installed. Portable tools are added to the process PATH by envload, including for OS-scheduled jobs; no machine-wide PATH edit is needed.
- Downloads use HTTPS and approved hosts only. BtbN archives use published SHA-256 digests/checksums; macOS executable hashes are pinned. Archive paths, links, devices, missing executables and duplicate executables are not blindly extracted. Downloads are not included in this source ZIP.

## Preserved and corrected behavior

- Versioned timer suffix default `1.5`, configurable in the setup page. Existing names are refused rather than force-replaced; unrelated timers are never disabled.
- YouTube remains the principal completion destination; secondary platform failures remain logged and do not repeat completed main uploads.
- Electronics & technology and Other niches retain topic/direction context. Metadata is scoped per queue, and separate folders keep separate channel settings.
- Separate YouTube upload/search/other quota estimates remain in place; Google Cloud Console is authoritative across shared projects/folders.
- Example `paste-here` / `paste-key-here` values no longer count as connected accounts or configured keys in diagnostics, publishing choices or the setup checklist.

## Validation

- 49 automated offline tests passed, covering the prior release plus installer source allowlisting, checksum failure, archive extraction, missing/duplicate executables, existing-tool reuse, failure reporting, timeouts, action concurrency, job/schedule guards, local account isolation, HTTP host/token protections, handoff readiness and honest checklist states.
- A real clean Linux installation passed in a disposable project directory: fresh application venv/package installation, existing FFmpeg capability verification, real two-second audio/video/subtitle rendering, ffprobe stream verification, starting the account setup child, ready-file handoff and HTTP serving of installer/status/sample pages. No real account credentials, uploads or OS timers were used.
- Python source compilation, embedded JavaScript syntax, HTML element IDs, POSIX launcher syntax and ZIP contents/integrity were checked during packaging.
- Windows/macOS native launchers, their downloaded binaries and native timer registration still need live target-machine validation. PowerShell execution is not available in the review environment. Download-failure and checksum-rejection paths were tested with substitutes; the clean Linux run reused compatible system FFmpeg rather than downloading another copy. Live Gemini/voice services, OAuth sign-ins and social uploads still need configured-account trials. Full visual browser automation was not available; local HTTP and JavaScript syntax checks do not replace visual browser testing.

## Operating notes

Keep the launcher open until setup/installation/generation actions finish. Closing it stops its setup servers; it does not remove installed timers. Keep each channel in a permanent separate folder. Do not move a folder while its timer is registered. Due jobs can start immediately when enabling a timer. Windows/macOS timers require a signed-in session; Linux automatic scheduling requires systemd user services. Keep the computer awake and online.

Corporate security policy, unavailable package repositories, service outages, expiring tokens and platform review requirements can still block a step; errors are surfaced and retryable, not labelled success. Optional Kokoro/TikTok/X paths from the original application remain present; the standard guided installation uses the existing online-voice workflow and YouTube/Facebook/Instagram interface. These optional paths were not tested live.

### Windows installation reliability

- Fixed optional Kokoro prompt failure in unattended setup.
- Native Windows 11 installation and application launch confirmed using Python 3.13.1.
- Fresh installation through the corrected launcher remains to be verified.
