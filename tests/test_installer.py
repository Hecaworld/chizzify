"""Dependency-free system installer regression tests. No real system installation or network."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('system_installer_tests',SOURCE/'bootstrap'/'installer.py')
b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.stack=contextlib.ExitStack();self.addCleanup(self.stack.close)
        for key,value in [('ROOT',self.root),('VENDOR',self.root/'vendor'/'ffmpeg'/'bin'),('LOG_PATH',self.root/'logs'/'setup.log'),('SAMPLE',self.root/'temp_assets'/'check'/'media-check.mp4'),('APP_PROCESS',None)]:
            self.stack.enter_context(patch.object(b,key,value))
        self.stack.enter_context(patch.dict(b.STATE,{'state':'idle','action':'','ok':None,'checks':{},'log':'','app_url':None}))

    def test_rejects_unapproved_download_sources(self):
        for url in ['http://github.com/file','https://evil.example/file','file:///etc/passwd','https://github.com.evil.example/file']:
            with self.assertRaises(ValueError):b.check_url(url)
        b.check_url('https://github.com/BtbN/FFmpeg-Builds/releases/latest')

    def test_checksum_mismatch_is_rejected(self):
        p=self.root/'data';p.write_bytes(b'changed download')
        with self.assertRaisesRegex(RuntimeError,'checksum'):b.verify(p,'0'*64)
        b.verify(p,hashlib.sha256(p.read_bytes()).hexdigest())

    def test_zip_extracts_basenames_without_path_traversal(self):
        archive=self.root/'tools.zip'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('../../escape/ffmpeg',b'ffmpeg')
            z.writestr('folder/bin/ffprobe',b'ffprobe')
            z.writestr('../do-not-extract',b'other')
        b.extract_binaries(archive,self.root/'out',['ffmpeg','ffprobe'])
        self.assertEqual((self.root/'out'/'ffmpeg').read_bytes(),b'ffmpeg')
        self.assertFalse((self.root/'do-not-extract').exists())
        self.assertFalse((self.root/'escape').exists())

    def test_tar_rejects_links_in_place_of_binaries(self):
        archive=self.root/'tools.tar.xz'
        with tarfile.open(archive,'w:xz') as tar:
            info=tarfile.TarInfo('ffmpeg');info.type=tarfile.SYMTYPE;info.linkname='/etc/passwd';tar.addfile(info)
        with self.assertRaisesRegex(RuntimeError,'invalid executable'):b.extract_binaries(archive,self.root/'out',['ffmpeg'])

    def test_missing_or_duplicate_tools_are_rejected(self):
        archive=self.root/'tools.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('ffmpeg',b'one')
        with self.assertRaisesRegex(RuntimeError,'all required'):b.extract_binaries(archive,self.root/'out',['ffmpeg','ffprobe'])
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('one/ffmpeg',b'one');z.writestr('two/ffmpeg',b'two')
        with self.assertRaisesRegex(RuntimeError,'duplicate'):b.extract_binaries(archive,self.root/'out',['ffmpeg'])

    def test_correct_system_tools_are_kept(self):
        with patch.object(b,'ffmpeg_checks',return_value={'ok':True}),patch.object(b,'download') as download:
            b.install_media()
        download.assert_not_called()

    def test_failed_download_does_not_install_tools(self):
        with patch.object(b,'ffmpeg_checks',return_value={'ok':False}),patch.object(b,'download',side_effect=RuntimeError('network down')):
            with self.assertRaisesRegex(RuntimeError,'network down'):b.install_media()
        self.assertFalse(b.VENDOR.exists())

    def test_downloaded_tools_require_correct_digest_before_execution(self):
        name='ffmpeg-master-latest-linux64-gpl.tar.xz'
        def download(url,dest,max_bytes=None):
            dest=Path(dest)
            if url.endswith('/latest'):
                dest.write_text(json.dumps({'assets':[{'name':name,'browser_download_url':'https://github.com/fake','digest':'sha256:'+'0'*64}]}))
            else:dest.write_bytes(b'not the claimed archive')
            return dest
        with patch.object(b,'SYSTEM','Linux'),patch.object(b.platform,'machine',return_value='x86_64'),patch.object(b,'ffmpeg_checks',return_value={'ok':False}),patch.object(b,'download',side_effect=download),patch.object(b,'extract_binaries') as extract:
            with self.assertRaisesRegex(RuntimeError,'checksum'):b.install_media()
        extract.assert_not_called();self.assertFalse(b.VENDOR.exists())

    def test_wrong_os_and_arbitrary_actions_rejected(self):
        with self.assertRaises(ValueError):b.start_action('all','WrongOS')
        with self.assertRaises(ValueError):b.start_action('shell command',b.SYSTEM)

    def test_concurrent_actions_rejected(self):
        with patch.dict(b.STATE,{'state':'running'}):
            with self.assertRaisesRegex(ValueError,'Wait'):b.start_action('all',b.SYSTEM)

    def test_active_jobs_and_schedules_block_repair(self):
        (self.root/'logs').mkdir();(self.root/'logs'/'.scheduler.lock').write_text('manual')
        with self.assertRaisesRegex(ValueError,'video job'):b.start_action('repair',b.SYSTEM)
        (self.root/'logs'/'.scheduler.lock').unlink()
        (self.root/'schedule.json').write_text(json.dumps({'series':{'enabled':True}}))
        with self.assertRaisesRegex(ValueError,'Pause'):b.start_action('repair',b.SYSTEM)

    def test_all_runs_all_required_stages(self):
        calls=[]
        with patch.object(b,'install_media',side_effect=lambda:calls.append('media')),patch.object(b,'install_packages',side_effect=lambda:calls.append('packages')),patch.object(b,'test_media',side_effect=lambda:calls.append('test')),patch.object(b,'inspect_system',return_value={'ready':True}):
            b.worker('all')
        self.assertEqual(calls,['media','packages','test']);self.assertTrue(b.snapshot()['ok'])

    def test_failed_checks_cannot_report_success(self):
        with patch.object(b,'install_media'),patch.object(b,'install_packages'),patch.object(b,'test_media'),patch.object(b,'inspect_system',return_value={'ready':False}):b.worker('all')
        self.assertFalse(b.snapshot()['ok'])
        self.assertIn('did not pass',b.snapshot()['message'])

    def test_repair_forces_package_reinstallation(self):
        with patch.object(b,'command') as command,patch.object(b,'inspect_system',return_value={'ready':True,'packages':{'ok':True}}):b.worker('repair')
        self.assertTrue(any('--force-reinstall' in [str(v) for v in call.args[0]] for call in command.call_args_list))
        self.assertTrue(b.snapshot()['ok'])

    def test_repair_failure_cannot_report_success(self):
        with patch.object(b,'command'),patch.object(b,'inspect_system',return_value={'ready':False,'packages':{'ok':False}}):b.worker('repair')
        self.assertFalse(b.snapshot()['ok'])

    def test_media_failure_is_visible_and_stops_following_stages(self):
        with patch.object(b,'install_media',side_effect=RuntimeError('download denied')),patch.object(b,'install_packages') as packages,patch.object(b,'inspect_system',return_value={'ready':False}):b.worker('all')
        packages.assert_not_called();self.assertFalse(b.snapshot()['ok']);self.assertIn('download denied',b.snapshot()['log'])

    def test_handoff_requires_ready_environment(self):
        with patch.object(b,'inspect_system',return_value={'ready':False}):
            with self.assertRaisesRegex(RuntimeError,'Complete installation'):b.open_app()

    def test_streaming_commands_finish_and_report_nonzero(self):
        b.command([sys.executable,'-c',"print('progress line')"],stream=True,timeout=10)
        self.assertIn('progress line',b.snapshot()['log'])
        with self.assertRaisesRegex(RuntimeError,'exit 3'):b.command([sys.executable,'-c','raise SystemExit(3)'],stream=True,timeout=10)

    def test_streaming_command_timeout_does_not_hang(self):
        with self.assertRaisesRegex(RuntimeError,'timed out'):b.command([sys.executable,'-c','import time;time.sleep(10)'],stream=True,timeout=.1)

    def test_environment_is_project_local(self):
        env=b.environment()
        self.assertEqual(env['CHIZZIFY_ENV_FILE'],str(self.root/'chizzify.env'))
        self.assertTrue(env['PATH'].startswith(str(b.VENDOR)))

    def test_http_authentication_and_bad_request_protection(self):
        (self.root/'bootstrap').mkdir();(self.root/'bootstrap'/'installer.html').write_text('<script>const TOKEN=__TOKEN__;</script>')
        server=ThreadingHTTPServer(('127.0.0.1',0),b.Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base='http://127.0.0.1:'+str(server.server_address[1])
        with opener.open(base+'/',timeout=5) as response:self.assertNotIn('__TOKEN__',response.read().decode())
        with self.assertRaises(urllib.error.HTTPError) as error:opener.open(base+'/api/state',timeout=5)
        self.assertEqual(error.exception.code,403)
        req=urllib.request.Request(base+'/api/action',data=json.dumps({'action':'shell','os':b.SYSTEM}).encode(),headers={'X-Setup-Token':b.TOKEN})
        with self.assertRaises(urllib.error.HTTPError) as error:opener.open(req,timeout=5)
        self.assertEqual(error.exception.code,400)
        req=urllib.request.Request(base+'/api/state',headers={'X-Setup-Token':b.TOKEN,'Host':'malicious.example'})
        with self.assertRaises(urllib.error.HTTPError) as error:opener.open(req,timeout=5)
        self.assertEqual(error.exception.code,403)


class OnboardingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(SOURCE/'src'))
        os.environ['CHIZZIFY_ENV_FILE']=os.devnull
        import setup_keys
        cls.setup=setup_keys

    def setUp(self):
        # Onboarding tests must not depend on real saved accounts.
        selected = patch.object(
            self.setup.multi,
            "selected",
            return_value=None
        )

        self.selected_mock = selected.start()
        self.addCleanup(selected.stop)

    def test_active_profile_takes_precedence(self):
        self.selected_mock.return_value = [
            (
                "youtube:123456",
                {"platform": "youtube"}
            ),
            (
                "instagram:654321",
                {"platform": "instagram"}
            )
        ]

        with patch.object(
            self.setup,
            "read_env",
            return_value={
                "YOUTUBE_REFRESH_TOKEN": "paste-here",
                "YOUTUBE_PRIVACY": "private"
            }
        ):
            configured, privacy = self.setup._configured()

        self.assertTrue(configured["youtube"])
        self.assertTrue(configured["instagram"])
        self.assertFalse(configured["facebook"])
        self.assertEqual(privacy, "private")

    def test_disabled_profile_does_not_use_legacy_credentials(self):
        self.selected_mock.return_value = []

        with patch.object(
            self.setup,
            "read_env",
            return_value={
                "YOUTUBE_CLIENT_ID": "test-client",
                "YOUTUBE_CLIENT_SECRET": "test-secret",
                "YOUTUBE_REFRESH_TOKEN": "test-refresh",
                "FB_PAGE_ID": "123456",
                "FB_PAGE_ACCESS_TOKEN": "test-token",
                "IG_USER_ID": "654321"
            }
        ):
            configured, privacy = self.setup._configured()

        self.assertFalse(configured["youtube"])
        self.assertFalse(configured["facebook"])
        self.assertFalse(configured["instagram"])

    def test_example_keys_are_not_connected_accounts(self):
        import envload
        for value in ['',None,'12345','paste-key-here','paste-here']:
            self.assertFalse(envload.configured_value(value))
        with patch.object(self.setup,'read_env',return_value={'YOUTUBE_CLIENT_ID':'paste-here','YOUTUBE_CLIENT_SECRET':'paste-here','YOUTUBE_REFRESH_TOKEN':'paste-here'}):
            self.assertFalse(self.setup._configured()[0]['youtube'])

    def test_installer_link_is_only_local(self):
        with patch.dict(os.environ,{'CHIZZIFY_INSTALLER_URL':'https://evil.example/'}):self.assertEqual(self.setup.installer_url(),'')
        with patch.dict(os.environ,{'CHIZZIFY_INSTALLER_URL':'http://127.0.0.1:8750/'}):self.assertEqual(self.setup.installer_url(),'http://127.0.0.1:8750/')

    def test_checklist_does_not_invent_generation_or_upload_success(self):
        with patch.object(self.setup,'read_env',return_value={}),patch.object(self.setup.jobs,'list_jobs',return_value=[]),patch.object(self.setup.install_tick,'status',return_value={'active':False}):
            data=self.setup.api_onboarding({})
        self.assertFalse(data['complete']);self.assertFalse(data['steps'][0]['ok']);self.assertFalse(data['steps'][4]['ok']);self.assertFalse(data['steps'][5]['ok'])

    def test_checklist_recognizes_recorded_youtube_success_despite_fb_failure(self):
        history=[{'state':'done','result':{'short':'video.mp4','upload':{'youtube_short':{'ok':True},'facebook_short':{'ok':False}}}}]
        with patch.object(self.setup,'read_env',return_value={}),patch.object(self.setup.jobs,'list_jobs',return_value=history),patch.object(self.setup.install_tick,'status',return_value={'active':False}):data=self.setup.api_onboarding({})
        self.assertTrue(data['steps'][4]['ok']);self.assertTrue(data['steps'][5]['ok'])


if __name__=='__main__':unittest.main()
