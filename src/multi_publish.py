"""Dispatch rendered files sequentially with isolated credentials and durable attempt records."""
import hashlib,json,os
from pathlib import Path
import multi_accounts as A

def dispatch(path,title,description,tags,hashtags,privacy,platforms=None,short=True,series_title=None):
    import pipeline as P, publishers, quota
    targets=A.selected(platforms)
    if targets is None: raise ValueError('No active multi-account profile')
    if not short: targets=[(k,r) for k,r in targets if r['platform']!='instagram']
    results={}; digest=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): digest.update(block)
    folder=A.accounts.STORE/'attempts'; folder.mkdir(mode=0o700,exist_ok=True)
    for key,rec in targets:
        marker=folder/(hashlib.sha256((digest.hexdigest()+key).encode()).hexdigest()+'.json')
        if marker.exists():
            prior=json.loads(marker.read_text()); results[key]=prior; continue
        platform=rec['platform']
        if platform=='youtube' and not quota.can_spend(quota.UNITS['youtube_upload']):
            results[key]={'ok':False,'detail':'Quota guard; not attempted'}; continue
        # An interrupted or ambiguous upload must never be automatically repeated.
        pending={'ok':False,'detail':'Attempt started; verify remote status before retry'}
        try:
            fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:
            results[key]=pending; continue
        with os.fdopen(fd,'w') as f: json.dump(pending,f)
        try:
            with A.credentials(rec):
                if platform=='youtube':
                    detail=P.upload_to_youtube(path,title=title,description=description,tags=tags,privacy=privacy,short=short)
                    if series_title:
                        try:
                            from youtube_playlists import add_to_series_playlist
                            add_to_series_playlist(detail,series_title)
                        except Exception: print('Playlist assignment pending for '+key)
                elif platform=='facebook' and not short: detail=publishers.post_facebook_video(path,title,description)
                else:
                    caption=title+'\n\n'+description+'\n\n'+' '.join(hashtags[:15])
                    detail=(publishers.post_facebook if platform=='facebook' else publishers.post_instagram)(path,caption)
            result={'ok':True,'detail':detail}
        except Exception as exc:
            result={'ok':False,'detail':type(exc).__name__+': verify remote status before retry'}
        A.atomic(marker,result); results[key]=result
        print(key, 'OK' if result['ok'] else result['detail'])
    return results
