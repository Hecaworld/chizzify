# Chizzify 1.5 — Linux publishing profile improvement

This is one complete source application folder, based on the uploaded Chizzify 1.5 version.

## What changed
- The selected local publishing profile is recorded in `.local_accounts/active_profile`.
- Each Chizzify process, including background upload jobs, loads the selected profile before publishing. This avoids stale/missing YouTube OAuth credentials in the upload process.
- Saving, connecting or switching profiles updates the selection.
- Existing video creation, publishing and scheduler code is otherwise retained.

## Upgrade safely
1. **Keep a backup** of your current working `chizzify-1.5` directory.
2. Extract this folder separately. Copy your existing **private** `chizzify.env` and `.local_accounts/` directory into the new folder, retaining file permissions. Do not share those files.
3. If needed, copy your existing `timer.json`, `scheduler_state.json`, `jobs/`, `logs/`, other state and generated videos. These are intentionally not included in the downloadable package. **Do not replace your existing timers.**
4. The included `schedule.json` has all jobs OFF, as in your uploaded baseline. Do not change or re-enable the schedule unless you choose to.
5. On Linux launch with `sh 'Start Chizzify.sh'` or use `python3 chizzify.py accounts use personal` from the application directory if that profile exists.
6. Run `python3 chizzify.py accounts list` and `python3 chizzify.py schedule` to check the profile and paused schedule.

The launcher can install application dependencies. This is not yet a bundled AppImage/.deb or a hosted multi-user sign-in dashboard. Google/Meta app configuration and platform authorization requirements still apply.

## Security
No API keys, OAuth tokens, local publishing profiles, user-specific timer files, or generated video files from the upload are included in this ZIP. Keep your private credentials only on your computer.
