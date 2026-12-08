from pathlib import Path
"""Regression tests for the 1.5 fixes: env preview, stale environment, Gemini busy handling, topic adding, no native dialogs."""
import os, re, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import envload, gemini_models, setup_keys


class StatusPreview(unittest.TestCase):
    def test_every_tab_has_a_ledger_entry(self):
        tabs = re.findall(r'id="tab-([a-z]+)"', setup_keys.PAGE)
        self.assertTrue(tabs)
        for t in tabs:
            self.assertIn(t, setup_keys.TAB_KEYS, f"tab {t} missing from TAB_KEYS (this crashed the page at start-up)")

    def test_status_reports_values_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "chizzify.env")
            Path(path).write_text('GEMINI_API_KEY="AIzaSyABCDEFGHIJKLMNOPQRSTUV"\nFB_PAGE_ID=12345678\nPEXELS_API_KEY=paste-key-here\n')
            with mock.patch.object(setup_keys, "ENV_FILE", path), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PEXELS_API_KEY", None); os.environ.pop("GEMINI_API_KEY", None)
                r = setup_keys.api_status({})
        self.assertTrue(r["configured"]["GEMINI_API_KEY"])
        self.assertFalse(r["configured"]["PEXELS_API_KEY"])          # placeholder is not a key
        self.assertEqual(r["values"]["FB_PAGE_ID"], "12345678")
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUV", r["values"]["GEMINI_API_KEY"])   # secrets are shortened
        self.assertTrue(r["values"]["GEMINI_API_KEY"].startswith("AIza"))

    def test_page_script_starts_status_before_tabs(self):
        js = setup_keys.PAGE
        self.assertLess(js.index("refreshStatus().catch((e) => showError(e"), js.index('showTab("accounts")'))

    def test_no_native_dialogs_anywhere(self):
        for rel in ("src/setup_keys.py", "bootstrap/installer.html"):
            text = Path(os.path.join(ROOT, rel)).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"(?<![A-Za-z.])(alert|confirm|prompt)\(", text), rel + " uses a native browser dialog")


class StaleEnvironment(unittest.TestCase):
    def test_placeholder_in_environment_does_not_hide_file_key(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.env"); Path(path).write_text("GEMINI_API_KEY=AIzaRealKeyRealKeyRealKey1234\n")
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "paste-key-here", "CHIZZIFY_ENV_FILE": path}), \
                 mock.patch.object(envload, "_done", False):
                envload.init()
                self.assertEqual(os.environ["GEMINI_API_KEY"], "AIzaRealKeyRealKeyRealKey1234")

    def test_child_env_drops_values_copied_from_file(self):
        with mock.patch.dict(os.environ, {"FROM_FILE_KEY": "old", "SHELL_KEY": "keep"}), mock.patch.object(envload, "FROM_FILE", {"FROM_FILE_KEY"}):
            env = envload.child_env()
        self.assertNotIn("FROM_FILE_KEY", env); self.assertEqual(env["SHELL_KEY"], "keep")


class Busy(Exception):
    def __init__(self, code, msg): super().__init__(msg); self.code = code


class GeminiFallback(unittest.TestCase):
    def run_chain(self, behaviour, chain=("a", "b", "c")):
        calls, logs = [], []
        def fn(model):
            calls.append(model); return behaviour(model, len(calls))
        out = gemini_models.call_with_fallback(fn, chain=list(chain), waits=(0, 0), log=logs.append, sleep=lambda s: None)
        return out, calls, logs

    def test_retries_same_model_then_succeeds(self):
        out, calls, _ = self.run_chain(lambda m, n: "ok" if n == 3 else (_ for _ in ()).throw(Busy(503, "503 UNAVAILABLE high demand")))
        self.assertEqual((out, calls), ("ok", ["a", "a", "a"]))

    def test_falls_through_to_next_model(self):
        def b(m, n):
            if m != "c": raise Busy(503, "UNAVAILABLE")
            return "from c"
        out, calls, _ = self.run_chain(b)
        self.assertEqual(out, "from c"); self.assertEqual(calls.count("a"), 3)

    def test_missing_model_is_skipped_without_retrying(self):
        def b(m, n):
            if m == "a": raise Busy(404, "404 NOT_FOUND model not found")
            return m
        out, calls, _ = self.run_chain(b)
        self.assertEqual((out, calls), ("b", ["a", "b"]))

    def test_zero_quota_is_skipped(self):
        def b(m, n):
            if m == "a": raise Busy(429, "429 RESOURCE_EXHAUSTED quota limit: 0")
            return m
        self.assertEqual(self.run_chain(b)[1], ["a", "b"])

    def test_bad_key_stops_immediately(self):
        with self.assertRaises(gemini_models.GeminiKeyError):
            self.run_chain(lambda m, n: (_ for _ in ()).throw(Busy(400, "API key not valid. Please pass a valid API key.")))

    def test_everything_busy_gives_clear_error(self):
        with self.assertRaises(gemini_models.GeminiUnavailable) as cm:
            self.run_chain(lambda m, n: (_ for _ in ()).throw(Busy(503, "UNAVAILABLE")))
        self.assertIn("busy", str(cm.exception).lower()); self.assertIn("key", str(cm.exception).lower())

    def test_real_bugs_are_not_swallowed(self):
        with self.assertRaises(KeyError):
            self.run_chain(lambda m, n: {}["nope"])

    def test_chain_honours_env(self):
        with mock.patch.dict(os.environ, {"GEMINI_TEXT_MODEL": "x", "GEMINI_TEXT_FALLBACKS": "y, x ,z"}):
            self.assertEqual(gemini_models.model_chain(), ["x", "y", "z"])


class TopicAdding(unittest.TestCase):
    def setUp(self):
        import store
        self.store = store
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(store, "ROOT", self.tmp.name), mock.patch.object(store, "BACKUP_DIR", os.path.join(self.tmp.name, "topic_lists", "backups")),
                        mock.patch.object(store, "TOPIC_META", os.path.join(self.tmp.name, "topic_meta.json"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        mock.patch.stopall(); self.tmp.cleanup()

    def test_add_keeps_existing_and_skips_duplicates_then_remove(self):
        s = self.store
        s.save_topic_list("parenting", "One\nTwo | Tag", "replace", "christian", "")
        with open(s._path("parenting"), "w") as f: f.write("# Series 1: Heading\n\nOne\nTwo | Tag\n")
        r = s.save_topic_list("parenting", "two\nThree\n# note\nFour | A, B", "append", "christian", "")
        self.assertTrue(Path(s._path("parenting")).read_text().startswith("# Series 1: Heading\n\nOne"))   # append keeps your headings
        self.assertEqual((r["added"], r["duplicates"], r["total"]), (2, 1, 4))
        self.assertEqual([t for t, _ in s.read_list("parenting")], ["One", "Two", "Three", "Four"])
        items = s.list_items("parenting"); self.assertEqual(items[0]["status"], "waiting")
        raw = Path(s._path("parenting")).read_text()
        with open(s._path("parenting"), "w") as f: f.write("# Series 1: Heading\n" + raw.split("\n", 1)[1].replace("Three", "Three") + "\n# Series 2\n")
        s.remove_topic("parenting", "Three")
        kept = Path(s._path("parenting")).read_text()
        self.assertIn("# Series 1: Heading", kept); self.assertIn("# Series 2", kept)     # headings survive a removal
        self.assertEqual([t for t, _ in s.read_list("parenting")], ["One", "Two", "Four"])
        with self.assertRaises(ValueError): s.remove_topic("parenting", "Nope")


class OwnLists(unittest.TestCase):
    """A list you create yourself: created, scheduled, posted from, and deleted."""
    def setUp(self):
        import store, scheduler
        self.store, self.scheduler = store, scheduler
        self.tmp = tempfile.TemporaryDirectory(); d = self.tmp.name
        for name, val in (("ROOT", d), ("BACKUP_DIR", os.path.join(d, "backups")), ("TOPIC_META", os.path.join(d, "meta.json")),
                          ("CUSTOM_FILE", os.path.join(d, "custom_lists.json")), ("SCHEDULE_FILE", os.path.join(d, "schedule.json")),
                          ("SCHEDULER_STATE", os.path.join(d, "sched_state.json"))):
            mock.patch.object(store, name, val).start()
        store.register_customs()

    def tearDown(self):
        mock.patch.stopall(); self.store.register_customs(); self.tmp.cleanup()

    def test_create_add_and_independent_from_builtins(self):
        s = self.store
        made = s.create_list("Marriage Advice", "other", "Warm advice for married couples. Practical, encouraging, no judgement.", "Listen first\nDate night | Marriage")
        self.assertEqual((made["id"], made["added"]), ("c_marriage_advice", 2))
        self.assertIn("c_marriage_advice", s.TOPIC_LISTS)
        r = s.save_topic_list("c_marriage_advice", "Forgive quickly\nlisten first", "append", "other", "Warm advice for married couples. Practical, encouraging, no judgement.")
        self.assertEqual((r["added"], r["duplicates"], r["total"]), (1, 1, 3))
        self.assertEqual(s.niche_for("Forgive quickly", "c_marriage_advice")[0], "other")
        self.assertEqual([t for t, _ in s.read_list("parenting")], [])              # untouched
        with self.assertRaises(ValueError): s.create_list("marriage advice", "other", "x" * 60)    # duplicate name
        with self.assertRaises(ValueError): s.create_list("!!", "christian")                       # bad name
        with self.assertRaises(ValueError): s.create_list("Bad Niche", "other", "too short")        # niche rejected, nothing half-made
        self.assertNotIn("c_bad_niche", s.TOPIC_LISTS)

    def test_schedule_and_scheduler_include_it(self):
        s, sc = self.store, self.scheduler
        s.create_list("Marriage Advice", "christian", "", "One topic")
        sched = s.default_schedule(); sched["c_marriage_advice"] = {"enabled": True, "times": ["20:00"], "platforms": None}
        clean = s.validate_schedule(sched)
        self.assertTrue(clean["c_marriage_advice"]["enabled"])
        self.assertEqual(s.estimate(clean)["series_posts"], 3)       # 2 from the default series times + 1 from your list
        import datetime
        due, _ = sc.due_slots(clean, {"ran": {}}, datetime.datetime.combine(datetime.date.today(), datetime.time(20, 5)))
        self.assertIn(("c_marriage_advice", "20:00"), [(j, h) for _, j, h in due])
        cmd, _ = sc.command_for("c_marriage_advice", clean)
        self.assertEqual(cmd[-3:], ["run", "--series", "c_marriage_advice"])
        bad = s.default_schedule(); bad["c_marriage_advice"] = {"enabled": True, "times": []}
        with self.assertRaises(ValueError) as cm: s.validate_schedule(bad)
        self.assertIn("Marriage Advice", str(cm.exception))                         # message uses the list's name

    def test_run_next_uses_the_lists_niche_and_title(self):
        import series
        s = self.store
        s.create_list("Marriage Advice", "other", "Warm advice for married couples. Practical, encouraging, no judgement.", "Listen first")
        seen = {}
        def fake(topic, **kw):
            seen.update(kw); seen["topic"] = topic
            return {"title": "T", "results": {"youtube_long": {"detail": "u"}}}
        with mock.patch.object(series, "run_series_post", fake), mock.patch.object(series.P, "read_topic_entries", lambda f: s.read_list("c_marriage_advice")), \
             mock.patch.object(series.P, "load_state", lambda f: s.read_state("c_marriage_advice")), mock.patch.object(series.P, "save_state", lambda st, f: None), mock.patch.object(series.P, "get_youtube_service", lambda: object()):
            made = series.run_next(1, upload=True, series_kind="c_marriage_advice")
        self.assertEqual(made, 1)
        self.assertEqual((seen["topic"], seen["niche"], seen["series_title"]), ("Listen first", "other", "Marriage Advice"))
        self.assertIn("married couples", seen["description"])

    def test_delete_keeps_a_copy(self):
        s = self.store
        s.create_list("Marriage Advice", "christian", "", "One topic")
        r = s.delete_list("c_marriage_advice")
        self.assertNotIn("c_marriage_advice", s.TOPIC_LISTS); self.assertTrue(r["backup"])
        with self.assertRaises(ValueError): s.delete_list("series")                  # built-ins cannot be deleted


class YouTubeSignIn(unittest.TestCase):
    """The 'invalid_scope' upload failure: refresh must not demand scopes, and credential problems must never burn a topic."""
    def _service(self, refresh_error=None, granted=None):
        import pipeline
        made = {}
        class FakeCreds:
            token = "tok"
            def __init__(self, **kw): made.update(kw)
            def refresh(self, request):
                if refresh_error: raise Exception(refresh_error)
        env = {"YOUTUBE_CLIENT_ID": "cid-1234567890", "YOUTUBE_CLIENT_SECRET": "sec-1234567890", "YOUTUBE_REFRESH_TOKEN": "1//refresh-1234567890", "YOUTUBE_CHANNEL_ID": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(pipeline, "Credentials", FakeCreds), \
             mock.patch.object(pipeline, "_granted_scopes", lambda tok: granted), mock.patch.object(pipeline, "build", lambda *a, **k: "service"):
            return pipeline, made, pipeline.get_youtube_service()

    def test_refresh_asks_for_no_scope_list(self):
        _, made, svc = self._service(granted={"https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"})
        self.assertEqual(svc, "service"); self.assertNotIn("scopes", made)

    def test_expired_sign_in_gives_a_plain_message(self):
        with self.assertRaises(Exception) as cm:
            self._service(refresh_error="('invalid_grant: Token has been expired or revoked.', {})")
        self.assertEqual(type(cm.exception).__name__, "YouTubeAuthError")
        self.assertIn("7 days", str(cm.exception))

    def test_missing_upload_permission_is_caught_before_any_video_is_made(self):
        with self.assertRaises(Exception) as cm:
            self._service(granted={"https://www.googleapis.com/auth/youtube.readonly"})
        self.assertIn("permission to upload", str(cm.exception))

    def test_auth_problem_is_an_outage_not_a_failed_topic(self):
        import pipeline
        self.assertTrue(issubclass(pipeline.YouTubeAuthError, pipeline.ServiceOutage))

    @__import__("unittest.mock", fromlist=["patch"]).patch("multi_accounts.active", new=lambda: "")
    @__import__("unittest.mock", fromlist=["patch"]).patch("multi_accounts.selected", new=lambda *args, **kwargs: None)
    def test_preflight_stops_the_run_before_generating(self):
        import series, store
        with tempfile.TemporaryDirectory() as d:
            for name, val in (("ROOT", d), ("TOPIC_META", os.path.join(d, "m.json"))):
                mock.patch.object(store, name, val).start()
            Path(os.path.join(d, "series_topics.txt")).write_text("One\n")
            def boom(): raise series.P.YouTubeAuthError("not connected")
            called = []
            with mock.patch.object(series.P, "get_youtube_service", boom), mock.patch.object(series, "run_series_post", lambda *a, **k: called.append(1)), \
                 mock.patch.object(series.P, "read_topic_entries", lambda f: [("One", [])]), mock.patch.object(series.P, "load_state", lambda f: {"done": [], "failures": {}}):
                made = series.run_next(1, upload=True)
            mock.patch.stopall()
        self.assertEqual((made, called, series.PROBLEM["kind"]), (0, [], "outage"))


class ProgressPanel(unittest.TestCase):
    LOG = """===== 2026-11-23 22:01:19 starting parenting =====
=== Story post: Why Children Need a Hug [Other (describe it)] ===
Writing the long script ...
  Long draft 1: 12 scenes, 698 words (target 968-1298)
Creating image for Scene 1...
Creating image for Scene 2...
  Gemini is busy on gemini-3.5-flash-lite (try 1 of 3); waiting 6s. 503 UNAVAILABLE.
Generating voiceover audio & karaoke captions for Scene 2...
=== Assembling Final Video with Burned-in Subtitles & BGM ===
Rendering Scene 4 clip with animated subtitles...
Mixing background music into the final video (voice 100%, music 5%)...
Success! Final video generated: videos/x_long.mp4
Creating image for Scene 1...
Success! Final video generated: videos/x_short.mp4
=== Uploading to YouTube ===
!! Not started: Google says the saved YouTube sign-in has expired (invalid_grant)
===== 22:07:48 parenting finished with code 3 ====="""

    def states(self, upto=None, job="parenting"):
        import progress
        lines = self.LOG.splitlines()
        r = progress.parse(lines[:upto] if upto else lines, job)
        return r, {s["id"]: (s["state"], s["detail"]) for s in r["steps"]}

    def test_midway_shows_the_current_stage(self):
        r, st = self.states(upto=6)
        self.assertEqual(st["script"][0], "done"); self.assertEqual(st["long_images"], ("active", "Scene 2"))
        self.assertEqual(st["long_voice"][0], "pending"); self.assertEqual(r["topic"], "Why Children Need a Hug"); self.assertIsNone(r["code"])
        self.assertEqual(r["note"], "")
        self.assertIn("busy", self.states(upto=7)[0]["note"])                                          # the Gemini-busy line adds a note

    def test_later_stages_and_short_phase(self):
        _, st = self.states(upto=11)
        self.assertEqual((st["long_images"][0], st["long_voice"][0], st["long_render"][0]), ("done", "done", "active"))
        self.assertEqual(st["long_render"][1], "Mixing in the music")
        _, st = self.states(upto=13)
        self.assertEqual((st["long_render"][0], st["short_images"]), ("done", ("active", "Scene 1")))

    def test_failed_upload_is_pinpointed(self):
        r, st = self.states()
        self.assertEqual(st["publish"][0], "error"); self.assertEqual(st["short_render"][0], "done")
        self.assertIn("invalid_grant", r["error"]); self.assertEqual(r["code"], 3)

    def test_single_video_jobs_use_single_steps(self):
        import progress
        r = progress.parse(["===== 2026-11-24 15:00:00 starting trends =====", "=== Chizzify Pipeline Started: A topic ===", "Creating image for Scene 3..."], "trends")
        self.assertEqual([s["id"] for s in r["steps"] if s["state"] != "pending"], ["script", "images"])


class CreateListWithSchedule(unittest.TestCase):
    def test_posting_times_chosen_in_the_same_form_are_saved(self):
        import store
        with tempfile.TemporaryDirectory() as d:
            for name, val in (("ROOT", d), ("BACKUP_DIR", os.path.join(d, "b")), ("TOPIC_META", os.path.join(d, "m.json")),
                              ("CUSTOM_FILE", os.path.join(d, "c.json")), ("SCHEDULE_FILE", os.path.join(d, "s.json")),
                              ("SCHEDULER_STATE", os.path.join(d, "st.json"))):
                mock.patch.object(store, name, val).start()
            store.register_customs()
            try:
                r = setup_keys.api_lists_create({"name": "Marriage Advice", "niche": "christian", "text": "One",
                                                 "schedule": {"enabled": True, "times": ["19:30"]}})
                self.assertEqual(r["created"]["scheduled"], ["19:30"]); self.assertEqual(r["created"]["schedule_error"], "")
                self.assertTrue(store.load_schedule()["c_marriage_advice"]["enabled"])
                r2 = setup_keys.api_lists_create({"name": "Other List", "niche": "christian", "schedule": {"enabled": True, "times": []}})
                self.assertIn("at least one time", r2["created"]["schedule_error"])             # list still created, user told why
                self.assertIn("c_other_list", store.TOPIC_LISTS)
            finally:
                mock.patch.stopall(); store.register_customs()


if __name__ == "__main__":
    unittest.main()
