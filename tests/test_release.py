"""Offline regressions; no real timers, credentials, uploads or API calls."""
import contextlib
import importlib
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['CHIZZIFY_NO_CHDIR'] = '1'
os.environ['GEMINI_API_KEY'] = 'offline-test-placeholder'
os.environ['CHIZZIFY_ENV_FILE'] = os.devnull
# Ignore runner-specific proxy configuration; tests perform no external requests.
for key in list(os.environ):
    if key.lower() in ('http_proxy', 'https_proxy', 'all_proxy'):
        os.environ.pop(key)
import install_tick as timer
import niches
import store
import quota


class TimerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.stack = contextlib.ExitStack(); self.addCleanup(self.stack.close)

        self.stack.enter_context(
            patch.object(
                timer.startup_state,
                'MARKER',
                Path(self.root) / '.scheduler-paused'
            )
        )
        for key, value in [('ROOT', self.root), ('CONFIG', self.root + '/timer.json'), ('SCHEDULER', self.root + '/src/scheduler.py')]:
            self.stack.enter_context(patch.object(timer, key, value))
        self.stack.enter_context(patch.object(timer, 'registry_path', side_effect=lambda system, name: self.root + '/registry/' + name + '.json'))
        self.stack.enter_context(patch.object(timer, 'target_paths', side_effect=lambda system, name: [] if system == 'Windows' else [self.root + '/' + name + ext for ext in (['.service', '.timer'] if system == 'Linux' else ['.plist'])]))

    def result(self, code=0, out='', err=''):
        return subprocess.CompletedProcess([], code, out, err)

    def test_default_names_are_versioned(self):
        self.assertEqual(timer.names('1.5')['Linux'], 'chizzify-tick_1.5')
        self.assertEqual(timer.names('1.5')['Windows'], 'Chizzify tick_1.5')
        self.assertEqual(timer.names('1.5_electronics')['Darwin'], 'com.chizzify.tick_1.5_electronics')

    def test_rejects_shell_and_path_suffixes(self):
        for value in ('../other', 'a b', 'x;echo', '', '_x', 'a'*49):
            with self.assertRaises(ValueError): timer.suffix_value(value)

    def test_os_mismatch_is_rejected_before_execution(self):
        with patch.object(timer, 'SYSTEM', 'Linux'):
            with self.assertRaises(ValueError): timer.save_settings('1.5', 'Windows')

    def test_linux_units_quote_paths_and_bind_service(self):
        with patch.object(timer, 'ROOT', '/home/Joe Doe/100% channel'):
            svc, tmr = timer.linux_units('/home/Joe Doe/python', 'chizzify-tick_1.5')
        self.assertIn('WorkingDirectory="/home/Joe Doe/100%% channel"', svc)
        self.assertIn('ExecStart="/home/Joe Doe/python"', svc)
        self.assertIn('Unit=chizzify-tick_1.5.service', tmr)

    def test_mac_plist_escapes_paths(self):
        with patch.object(timer, 'ROOT', '/Users/Joe & Jane/channel'):
            data = plistlib.loads(timer.mac_plist('/Users/Joe & Jane/python', 'com.chizzify.tick_1.5').encode())
        self.assertEqual(data['WorkingDirectory'], '/Users/Joe & Jane/channel')
        self.assertEqual(data['Label'], 'com.chizzify.tick_1.5')

    def test_native_failures_do_not_report_success(self):
        for system in ('Linux', 'Darwin', 'Windows'):
            with self.subTest(system=system), patch.object(timer, 'SYSTEM', system), patch.object(timer, 'command', return_value=self.result(1)) as cmd, patch.object(timer, 'query', return_value={'active': False, 'detail': 'absent'}):
                timer.write_config({'suffix': '1.5_' + system, 'os': system, 'installed': None})
                def fail(args, check=True):
                    if check: raise RuntimeError('simulated permission failure')
                    return self.result(1)
                cmd.side_effect = fail
                with self.assertRaisesRegex(RuntimeError, 'permission failure'): timer.install()

    def test_windows_collision_never_replaces_existing_task(self):
        with patch.object(timer, 'SYSTEM', 'Windows'), patch.object(timer, 'command', return_value=self.result()) as cmd:
            timer.save_settings('1.5', 'Windows')
            with self.assertRaisesRegex(ValueError, 'already exists'): timer.install()
            self.assertTrue(all('/Create' not in call.args[0] for call in cmd.call_args_list))

    def test_owner_collision_rejects_other_folder(self):
        name = timer.names('1.5')['Linux']
        path = timer.registry_path('Linux', name)
        os.makedirs(os.path.dirname(path))
        Path(path).write_text(json.dumps({'root': '/another/folder'}))
        with self.assertRaisesRegex(ValueError, 'another folder'): timer.claim('Linux', name)

    def test_install_and_remove_only_selected_name(self):
        for system in ('Linux', 'Darwin', 'Windows'):
            with self.subTest(system=system), contextlib.ExitStack() as stack:
                stack.enter_context(
                    patch.object(timer, 'SYSTEM', system)
                )

                suffix = '1.5_' + system
                name = timer.names(suffix)[system]

                timer.write_config({
                    'suffix': suffix,
                    'os': system,
                    'installed': None
                })

                observations = (
                    [
                        {'active': False, 'detail': 'absent'},
                        {'active': True, 'detail': 'active'},
                        {'active': True, 'detail': 'active'}
                    ]
                    if system == 'Darwin'
                    else [
                        {'active': True, 'detail': 'active'},
                        {'active': True, 'detail': 'active'}
                    ]
                )

                stack.enter_context(
                    patch.object(
                        timer, 'query',
                        side_effect=observations
                    )
                )

                def native_command(args, check=True):
                    if (
                        system == 'Linux'
                        and '--property=FragmentPath' in args
                    ):
                        unit = args[3]
                        return self.result(
                            0, str(Path(self.root) / unit)
                        )

                    if (
                        system == 'Linux'
                        and '--property=DropInPaths' in args
                    ):
                        return self.result(0, '')

                    if (
                        system == 'Windows'
                        and '/Query' in args
                    ):
                        return self.result(1, '', 'Absent')

                    return self.result(0)

                cmd = stack.enter_context(
                    patch.object(
                        timer, 'command',
                        side_effect=native_command
                    )
                )

                registration = None

                if system == 'Windows':
                    registration = stack.enter_context(
                        patch.object(
                            timer, 'register_windows_task'
                        )
                    )

                    stack.enter_context(
                        patch.object(
                            timer, 'verify_windows_task',
                            return_value={
                                'startup_enabled': True,
                                'startup_mode': 'login',
                                'before_login': False
                            }
                        )
                    )

                if system in ('Linux', 'Darwin'):
                    stack.enter_context(
                        patch.object(
                            timer.os, 'getuid',
                            return_value=(
                                os.stat(self.root).st_uid
                            ),
                            create=True
                        )
                    )

                timer.install()

                self.assertEqual(
                    timer.config()['installed']['name'],
                    name
                )

                if registration is not None:
                    registration.assert_called_once_with(name)

                created_calls = [
                    call.args[0]
                    for call in cmd.call_args_list
                ]

                self.assertFalse(
                    any('/F' in args for args in created_calls)
                )

                if system == 'Linux':
                    for filename in timer.target_paths(system, name):
                        self.assertEqual(
                            os.stat(filename).st_mode & 0o022,
                            0
                        )

                timer.remove()

                self.assertIsNone(
                    timer.config()['installed']
                )

                self.assertTrue(
                    timer.startup_state.is_paused()
                )

                commands = str(cmd.call_args_list)

                self.assertNotIn(
                    'chizzify-trends.timer', commands
                )

                self.assertNotIn(
                    'setup_schedule.py', commands
                )

    def test_failed_cli_returns_nonzero(self):
        with patch.object(sys, 'argv', ['install_tick.py']), patch.object(timer, 'install', side_effect=RuntimeError('denied')), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(timer.main(), 1)


class NicheTests(unittest.TestCase):
    def test_electronics_direction_reaches_all_prompts(self):
        direction = 'Explain low-voltage circuits to beginners using practical analogies.'
        topic = 'Why a capacitor stores energy'
        long, sections = niches.build_long_prompt('electronics', topic, direction, 1100, 900, 1300)
        short = niches.build_short_prompt('electronics', topic, direction, 6)
        teaser = niches.build_teaser_prompt('electronics', direction, topic, '', 150, 250, topic, 'summary', 'opening')
        discover = niches.discovery('electronics', direction)
        for prompt in (long, short, teaser, discover['description']):
            self.assertIn(direction, prompt)
            self.assertNotIn('prayer', prompt.lower())
            self.assertNotIn('Jesus', prompt)
        for prompt in (long, short, teaser): self.assertIn(topic, prompt)
        self.assertIn('How it works', sections)
        self.assertNotIn('faith', niches.core_hashtags('electronics'))

    def test_other_requires_direction(self):
        with self.assertRaises(ValueError): niches.normalize('other', '')
        self.assertEqual(niches.normalize('other', 'A gardening channel for new apartment gardeners.')[0], 'other')

    def test_each_niche_receives_its_direction(self):
        for option in niches.options():
            niche = option['id']
            direction = 'Use clear analogies for an audience of complete beginners.'
            prompt, _ = niches.build_long_prompt(niche, 'A specific topic', direction, 1000, 900, 1200)
            self.assertIn(direction, prompt)
            self.assertIn(direction, niches.build_short_prompt(niche, 'A specific topic', direction, 6))

    def test_topic_metadata_persists_and_is_scoped_to_list(self):
        with tempfile.TemporaryDirectory() as d, patch.object(store, 'ROOT', d), patch.object(store, 'TOPIC_META', d + '/topic_meta.json'), patch.object(store, 'BACKUP_DIR', d + '/backups'):
            store.save_topic_list('series', 'How circuits work\nWhy capacitors matter', 'replace', 'electronics', 'Teach practical electronics to complete beginners.')
            store.save_topic_list('main', 'How circuits work', 'replace', 'other', 'A history channel covering the origins of modern inventions.')
            self.assertEqual(store.niche_for('How circuits work', 'series')[0], 'electronics')
            self.assertEqual(store.niche_for('How circuits work', 'main')[0], 'other')
            self.assertIn('complete beginners', store.niche_for('Why capacitors matter', 'series')[1])
            store.set_default_niche('trends', 'electronics', 'Explain gadgets and components without jargon.')
            self.assertEqual(store.get_default_niche('trends')[0], 'electronics')


class QuotaTests(unittest.TestCase):
    def test_buckets_are_independent(self):
        with tempfile.TemporaryDirectory() as d, patch.object(quota, 'FILE', d+'/quota.json'), patch.dict(os.environ, {'YOUTUBE_UPLOAD_LIMIT': '2', 'YOUTUBE_SEARCH_LIMIT': '1'}):
            quota.record(1, 'search', 'searches')
            self.assertFalse(quota.can_spend(1, 'searches'))
            self.assertTrue(quota.can_spend(2))
            quota.record(2, 'upload')
            self.assertFalse(quota.can_spend(1))

    def test_migrates_legacy_counters(self):
        with tempfile.TemporaryDirectory() as d, patch.object(quota, 'FILE', d+'/quota.json'):
            Path(quota.FILE).write_text(json.dumps({'day': quota.today_key(), 'used': 3301, 'log': [{'what': 'upload long', 'units':1600}, {'what':'upload short','units':1600}, {'what':'search','units':101}]}))
            self.assertEqual(quota.used_today(), 2)
            self.assertEqual(quota.used_today('searches'), 1)


class PublishingTests(unittest.TestCase):
    def test_youtube_success_social_failure_is_completed(self):
        import series
        result = {'results': {'youtube_long': {'ok':True,'detail':'youtube-url'}, 'youtube_short': {'ok':True,'detail':'short-url'}, 'facebook_long': {'ok':False,'detail':'denied'}, 'instagram_short': {'ok':False,'detail':'denied'}}, 'title':'Capacitors'}
        saved = []
        with patch.object(store, 'ensure_default_series_list'), patch.object(series.P, 'read_topic_entries', return_value=[('Capacitors',[])]), patch.object(series.P, 'load_state', return_value={'done':[], 'failures':{}}), patch.object(series.P, 'save_state', side_effect=lambda data, path:saved.append(data.copy())), patch.object(series.P, 'get_youtube_service', return_value=object()), patch.object(series, 'run_series_post', return_value=result):
            self.assertEqual(series.run_next(), 1)
        self.assertEqual(saved[0]['done'][0]['url'], 'youtube-url')
        self.assertFalse(saved[0]['done'][0]['social']['facebook_long']['ok'])

    def test_youtube_failure_leaves_topic_pending(self):
        import series
        state = {'done':[], 'failures':{}}
        with patch.object(store, 'ensure_default_series_list'), patch.object(series.P, 'read_topic_entries', return_value=[('Capacitors',[])]), patch.object(series.P, 'load_state', return_value=state), patch.object(series.P, 'save_state'), patch.object(series, 'run_series_post', side_effect=RuntimeError('YT failed')):
            self.assertEqual(series.run_next(), 0)
        self.assertEqual(state['done'], [])


class SetupControlTests(unittest.TestCase):
    def test_timer_api_rejects_wrong_os_and_preserves_settings(self):
        import setup_keys as setup
        with tempfile.TemporaryDirectory() as d, patch.object(timer, 'CONFIG', d+'/timer.json'), patch.object(timer, 'SYSTEM', 'Linux'):
            setup.api_timer_save({'suffix':'1.5_electronics','os':'Linux'})
            self.assertEqual(setup.api_timer_get({})['timer']['suffix'], '1.5_electronics')
            with self.assertRaises(setup.UserError): setup.api_timer_save({'suffix':'1.5','os':'Windows'})
            self.assertEqual(timer.config()['suffix'], '1.5_electronics')

    def test_control_actions_are_allowlisted(self):
        import setup_controls as controls
        with self.assertRaises(ValueError): controls.start('arbitrary-command', timer.SYSTEM)
        with self.assertRaises(ValueError): controls.start('install', 'NotThisOS')

    def test_cannot_change_timer_during_action(self):
        import setup_controls as controls
        with patch.dict(controls.STATE, {'state':'running'}):
            with self.assertRaises(ValueError): controls.save_timer('1.5', timer.SYSTEM)
            with self.assertRaises(ValueError): controls.start('check', timer.SYSTEM)

    def test_worker_failure_is_visible(self):
        import setup_controls as controls
        with patch.object(timer, 'install', side_effect=RuntimeError('OS permission denied')):
            controls.worker('install')
        result = controls.snapshot()
        self.assertFalse(result['ok'])
        self.assertIn('permission denied', result['output'])

    def test_all_timer_routes_have_ui_controls(self):
        import setup_keys as setup
        self.assertIn(('GET','/api/timer'), setup.ROUTES)
        self.assertIn(('POST','/api/timer'), setup.ROUTES)
        self.assertIn(('POST','/api/timer/action'), setup.ROUTES)
        for action in ['save','install','check','doctor','tick','remove']:
            self.assertIn('id="timer-' + action + '"', setup.PAGE)
        self.assertIn('X-Setup-Token', setup.PAGE)
        self.assertIn('hmac.compare_digest', Path(setup.__file__).read_text())

    @__import__("unittest.mock", fromlist=["patch"]).patch("multi_accounts.active", new=lambda: "")
    @__import__("unittest.mock", fromlist=["patch"]).patch("multi_accounts.selected", new=lambda *args, **kwargs: None)
    def test_actual_publish_keeps_social_failures_after_youtube_success(self):
        import series
        with patch.object(quota, 'can_spend', return_value=True), patch.object(series.P, 'upload_to_youtube', side_effect=['yt-long','yt-short']), patch.object(series.publishers, 'cross_post_long', return_value={'facebook_long':{'ok':False,'detail':'denied'}}), patch.object(series.publishers, 'cross_post', return_value={'instagram':{'ok':False,'detail':'denied'}}):
            result = series.publish('long.mp4','short.mp4',{'title':'long','description':'desc','plain':'plain','tags':[]},{'title':'short','clean_title':'short','description':'desc','tags':[],'hashtags':[]},'private',None)
        self.assertTrue(result['youtube_long']['ok'])
        self.assertTrue(result['youtube_short']['ok'])
        self.assertFalse(result['facebook_long']['ok'])
        self.assertFalse(result['instagram_short']['ok'])


if __name__ == '__main__': unittest.main()
