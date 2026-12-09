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

# Changelog

## v1.7.2 - Automatic Startup Update

### Added

- Linux boot startup enable and disable controls.
- Automatic Startup dashboard section.
- Startup status and timer ownership reporting.
- Folder-specific startup ownership safeguards.
- Twelve permanent automated startup tests.

### Changed

- Updated onboarding and scheduler instructions.
- Improved timer status reporting.
- Preserved configuration when disabling startup.

### Validation

- All 488 automated tests passed.
- Actual reboot-cycle validation remains pending.

## Chizzify AI v1.7.0

- Added multi-account publishing and local account profiles.
- Added secure Recovery Center and recovery CLI.
- Added durable checkpoints and duplicate protection.
- Added controlled publication and reconciliation.
- Hardened Instagram upload validation.
- Improved audio and MP4 rendering compatibility.
- Passed 476 automated regression tests.
- Documented intermittent Instagram upload failures.
- Preserved standalone operation without mandatory hosting.

## 1.7 — 2026-12-07 (source snapshot; release pending)
- Multi-account profiles, activation controls and bulk removal confirmation.
- Meta credential persistence and revised account interface.
- Private GitHub repository, sanitized configuration template and security exclusions.

## 1.6 — Standalone preview
- Standalone OAuth workflow.

## 1.5b — Historical
- Guided installer, dependency and media checks, timer isolation and setup progress.

## 1.5 — Historical
- Consolidated application and direct OAuth community edition.

### Windows installation reliability

- Fixed optional Kokoro prompt failure in unattended setup.
- Native Windows 11 installation and application launch confirmed using Python 3.13.1.
- Fresh installation through the corrected launcher remains to be verified.
