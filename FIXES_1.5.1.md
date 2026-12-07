# Chizzify 1.5 fixes (this update)

## What was wrong, and what changed

1. **The "Your env file" panel said everything was "not set".** On load the page called `showTab("accounts")`, but
   the panel's tab table had no `accounts` entry. That threw an error and stopped the line that loads your saved
   values. Fixed: the table is complete, saved values load first and independently, and a test now checks that every
   tab has an entry. Secrets show shortened (first and last 4 characters), IDs in full.
2. **A saved key was not used by videos.** Videos made from the page inherited the page's start-up environment, and a
   placeholder or older value there beat the file. Fixed: jobs re-read `chizzify.env` each time, and placeholder
   values never hide a real one.
3. **"Gemini did not return a usable script" (503 high demand).** Google's models are sometimes briefly overloaded.
   Fixed: every text call now waits and retries (5, 12, 25 seconds), then moves to fallback models, skips models your
   key cannot use, and stops with a clear message if the key itself is rejected. Scheduled runs treat a Gemini outage
   as "try later", not as a failed topic. New **Test script writing** button on the Gemini tab checks each model.
   Optional settings: `GEMINI_TEXT_MODEL`, `GEMINI_TEXT_FALLBACKS` (see chizzify.env.example).
4. **Adding topics.** New **Add topics** section: pick a list, paste or load topics, click Add. Existing topics, order
   and your `# Series` headings are never rewritten; duplicates are skipped. A tick-box can apply the chosen niche to
   the topics already in the list. **See and tidy a list** shows every topic with its progress and a Remove button
   (backup first). Replacing a whole list is now a separate, confirmed action.
5. **Pop-ups.** No browser alert/confirm/prompt boxes remain anywhere (including the installer). Messages, errors,
   confirmations, results and Google/Facebook sign-in steps all use themed modals that follow the page's light or dark
   look. Sign-in pages themselves open in a new tab from a button inside the modal (other websites cannot be shown inside
   this page); the modal waits and closes by itself.

## Files changed
src/setup_keys.py, src/store.py, src/envload.py, src/jobs.py, src/setup_controls.py, src/pipeline.py, src/series.py,
src/discover_topics.py, src/make.py, bootstrap/installer.html, chizzify.env.example.
New: src/gemini_models.py, tests/test_fixes.py (15 tests; the whole suite is 64).

## Heads-up
A topic list loaded without a niche is written as Christian faith. If your Parental Advice topics were added before a
niche was saved, use Add topics with the **Other** niche and tick "Also use this niche for the topics already in this list".


## Second update: your own lists, the upload failure, live progress

6. **"invalid_scope" upload failure (Parental Advice).** Uploading refreshed the YouTube sign-in while asking Google for three
   permissions. If the saved sign-in was granted fewer (Google lets you untick boxes on its consent screen), Google
   refuses with `invalid_scope`, even though the token is fine. Fixed: the refresh no longer demands a scope list, the
   permissions Google really granted are checked, and every problem is explained in plain words (expired or revoked sign-in,
   a Google Cloud app still in "Testing" which expires sign-ins after 7 days, wrong client ID, missing upload permission).
   The check now runs **before** any video is made, so a sign-in problem no longer wastes minutes of generation or uses up a
   topic's 3 tries. Connecting Google now warns straight away if a permission was left unticked.
   **To clear your current failure: Accounts & Channels, Connect Google / YouTube, leave every box ticked.**
7. **The scheduler reported failed runs as "ok".** A run whose topic failed still exited with code 0. It now exits with an
   error code, so the Schedule tab and `Check saved schedule now` show it as failed.
8. **Create your own lists.** Topics tab, Create a new list: name, niche, guidance, first topics and posting times in one form.
   Each list has its own topics, progress, niche, playlist (named after the list) and schedule block. Add topics, Replace,
   See and tidy, and Delete (topics are kept in topic_lists/backups) all work on it. Stored in `custom_lists.json`.
9. **Live progress on the Schedule tab.** Beside every schedule block: while a run is active it shows each stage (writing the
   scripts, pictures, voice and captions, assembling and mixing, publishing) with the scene it is on and any Gemini-busy
   waits. When idle it shows the next run and the last result; when a run fails it shows the exact reason and opens a modal.
10. Parental Advice now honours a niche you saved for its topics (before, it always used a fixed parenting description).

New files: src/progress.py (plus custom_lists.json at runtime). Tests: 78 in total.
