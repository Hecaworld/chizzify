import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
import accounts, setup_keys as setup
class Standalone(unittest.TestCase):
    def test_meta_reconnect(self):
        with tempfile.TemporaryDirectory() as d, patch.object(accounts,'STORE',Path(d)):
            p=accounts.profile_path('personal'); p.write_text(json.dumps({'credentials':{'FB_PAGE_ID':'1','YOUTUBE_REFRESH_TOKEN':'keep'}})); accounts.select_active('personal')
            self.assertFalse(accounts.update_active_meta({'FB_PAGE_ID':'2'},'Other',''))
            self.assertTrue(accounts.update_active_meta({'FB_PAGE_ID':'1','FB_PAGE_ACCESS_TOKEN':'new','IG_USER_ID':'3'},'Page','ig'))
            self.assertEqual(json.loads(p.read_text())['credentials']['YOUTUBE_REFRESH_TOKEN'],'keep')
            self.assertEqual(json.loads(p.read_text())['credentials']['FB_PAGE_ACCESS_TOKEN'],'new')
    def test_google_prefers_developer_config(self):
        with patch.object(setup,'read_env',return_value={'GOOGLE_DESKTOP_CLIENT_ID':'new','GOOGLE_DESKTOP_CLIENT_SECRET':'secret','YOUTUBE_CLIENT_ID':'old'}), patch.object(setup,'api_yt_start',return_value={}) as start:
            setup.api_connect_google({}); start.assert_called_once_with({'source':'manual','client_id':'new','client_secret':'secret'})
    def test_meta_replay(self):
        with patch.dict(setup.STATE,{'meta_oauth':{'state':''}}):
            self.assertIn('Invalid',setup.finish_meta_signin('code=abc'))
    def test_reject_web_client(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'client.json';p.write_text(json.dumps({'web':{'client_id':'x','client_secret':'y'}}))
            with self.assertRaises(setup.UserError): setup.read_client_file(str(p))
