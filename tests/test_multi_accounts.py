import json, os, sys, tempfile, unittest, types
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import accounts, multi_accounts as A, multi_publish as M
class Multi(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.p=patch.object(accounts,'STORE',Path(self.tmp.name)); self.p.start(); self.addCleanup(self.p.stop)
        A.atomic(accounts.profile_path('personal'),{'credentials':{'FB_PAGE_ID':'1','FB_PAGE_ACCESS_TOKEN':'token1','IG_USER_ID':'9'},'facebook_name':'First'})
        accounts.select_active('personal')
    def test_migrate_add_toggle(self):
        self.assertEqual(len(A.selected()),2)
        A.add({'FB_PAGE_ID':'2','FB_PAGE_ACCESS_TOKEN':'token2'},{'facebook':'Second'})
        self.assertEqual(len(A.selected()),3)
        A.change('personal','facebook:1','disable'); self.assertEqual(len(A.selected()),2)
        A.add({'FB_PAGE_ID':'1','FB_PAGE_ACCESS_TOKEN':'new'},{'facebook':'First'})
        self.assertEqual(len(A.selected()),2); self.assertEqual(A.registry()['facebook:1']['credentials']['FB_PAGE_ACCESS_TOKEN'],'new')
        self.assertNotIn('credentials',A.public('personal')[0])
    def test_dispatch_isolation_and_dedup(self):
        A.add({'FB_PAGE_ID':'2','FB_PAGE_ACCESS_TOKEN':'token2'},{'facebook':'Second'})
        calls=[]
        def post(*args):
            calls.append((os.environ['FB_PAGE_ID'],os.environ['FB_PAGE_ACCESS_TOKEN']))
            if os.environ['FB_PAGE_ID']=='1': raise RuntimeError('secret')
            return 'ok'
        pub=types.SimpleNamespace(post_facebook=post,post_instagram=lambda *a:'ig')
        q=types.SimpleNamespace(UNITS={'youtube_upload':1},can_spend=lambda n:True)
        f=Path(self.tmp.name)/'v.mp4'; f.write_bytes(b'video')
        with patch.dict(sys.modules,{'pipeline':types.SimpleNamespace(),'publishers':pub,'quota':q}):
            result=M.dispatch(f,'title','desc',[],[],'private'); again=M.dispatch(f,'title','desc',[],[],'private')
        self.assertEqual(calls,[('1','token1'),('2','token2')]); self.assertEqual(result,again); self.assertFalse(result['facebook:1']['ok']); self.assertTrue(result['facebook:2']['ok']); self.assertNotIn('secret',str(result))
    def test_all_disabled(self):
        for k,_ in A.selected(): A.change('personal',k,'disable')
        self.assertEqual(A.selected(),[])
