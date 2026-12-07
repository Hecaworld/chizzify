"""Version 2 profile registry; legacy profiles remain readable. No tokens in UI responses."""
import json, os, tempfile, threading
from contextlib import contextmanager
import accounts, envload
LOCK = threading.RLock()
FIELDS = {'youtube': ('YOUTUBE_CHANNEL_ID','YOUTUBE_CLIENT_ID','YOUTUBE_CLIENT_SECRET','YOUTUBE_REFRESH_TOKEN'), 'facebook': ('FB_PAGE_ID','FB_PAGE_ACCESS_TOKEN'), 'instagram': ('IG_USER_ID','IG_ACCESS_TOKEN')}

def active():
    p = accounts.STORE / 'active_profile'
    return p.read_text().strip() if p.exists() else ''

def atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def registry():
    accounts.ensure_store()
    p = accounts.STORE / 'destinations.registry'
    return json.loads(p.read_text()) if p.exists() else {}

def records(values, names):
    values = dict(values)
    if not envload.configured_value(values.get('IG_ACCESS_TOKEN')): values['IG_ACCESS_TOKEN'] = values.get('FB_PAGE_ACCESS_TOKEN','')
    for platform, keys in FIELDS.items():
        if all(envload.configured_value(values.get(k)) for k in keys):
            ident = values[keys[0]]
            yield platform+':'+ident, {'platform':platform,'name':names.get(platform) or ident,'credentials':{k:values[k] for k in keys}}

def load(name):
    with LOCK:
        path = accounts.profile_path(name)
        data = json.loads(path.read_text())
        if 'destinations' not in data:
            reg = registry(); members = {}
            for key, rec in records(data.get('credentials',{}), {p:data.get(p+'_name') for p in FIELDS}):
                reg.setdefault(key,rec); members[key]=True
            atomic(accounts.STORE/'destinations.registry',reg)
            data['destinations']=members; atomic(path,data)
        return data

def add(values,names):
    with LOCK:
        name = active()
        if not name:
            name='personal'; path=accounts.profile_path(name)
            if not path.exists(): atomic(path,{'credentials':{},'destinations':{}})
            accounts.select_active(name)
        data=load(name); reg=registry()
        for key,rec in records(values,names):
            reg[key]=rec; data['destinations'].setdefault(key,True)
        atomic(accounts.STORE/'destinations.registry',reg); atomic(accounts.profile_path(name),data)
        return name

def change(name,key,action):
    with LOCK:
        data=load(name); reg=registry()
        if key not in reg: raise ValueError('Unknown destination')
        members=data['destinations']
        if action=='remove': members.pop(key,None)
        elif action in ('enable','disable'): members[key]=action=='enable'
        else: raise ValueError('Invalid action')
        atomic(accounts.profile_path(name),data)

def public(name):
    data=load(name); reg=registry()
    return [{'id':k,'platform':v['platform'],'name':v['name'],'enabled':data['destinations'].get(k,False),'member':k in data['destinations']} for k,v in reg.items()]

def selected(platforms=None):
    name=active()
    if not name: return None
    data=load(name); reg=registry()
    return [(k,reg[k]) for k,on in data['destinations'].items() if on and (platforms is None or reg[k]['platform'] in platforms)]

@contextmanager
def credentials(rec):
    old={k:os.environ.get(k) for k in accounts.KEYS}
    try:
        for k in accounts.KEYS: os.environ[k]=rec['credentials'].get(k,'12345')
        yield
    finally:
        for k,v in old.items():
            if v is None: os.environ.pop(k,None)
            else: os.environ[k]=v
