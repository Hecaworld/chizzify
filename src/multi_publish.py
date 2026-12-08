"""Dispatch rendered files sequentially with isolated credentials and durable attempt records."""
import hashlib,json,os
from pathlib import Path
import multi_accounts as A
from publish_errors import failure_record
from publish_progress import tracking, checkpoint
from publish_recovery import assess
from publish_lock import attempt_lock, AttemptBusy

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
        platform = rec["platform"]
        marker=folder/(hashlib.sha256((digest.hexdigest()+key).encode()).hexdigest()+'.json')
        try:
            with attempt_lock(marker):
                if marker.exists():
                    try:
                        prior = json.loads(marker.read_text())

                        if not isinstance(prior, dict):
                            raise ValueError("Invalid attempt record")

                        if not isinstance(prior.get("ok"), bool):
                            raise ValueError("Invalid attempt status")

                        if not isinstance(prior.get("detail"), str):
                            raise ValueError("Invalid attempt detail")

                    except (OSError, ValueError):
                        prior = {
                            "ok": False,
                            "detail": (
                                "Attempt record unreadable; "
                                "verify remote status before retry"
                            ),
                            "category": "record_unreadable",
                            "retry_allowed": False,
                            "requires_verification": True,
                        }

                    if not prior["ok"]:
                        prior = {
                            **prior,
                            "recovery": assess(prior, platform)
                        }

                    results[key] = prior
                    continue
                if platform=='youtube' and not quota.can_spend(quota.UNITS['youtube_upload']):
                    results[key]={'ok':False,'detail':'Quota guard; not attempted'}; continue
                # An interrupted or ambiguous upload must never be automatically repeated.
                pending={'ok':False,'detail':'Attempt started; verify remote status before retry'}
                try:
                    fd=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                except FileExistsError:
                    results[key]=pending; continue
                with os.fdopen(fd, "w") as f:
                    json.dump(pending, f)
                    f.flush()
                    os.fsync(f.fileno())

                if os.name == "posix":
                    directory_fd = os.open(
                        str(folder),
                        os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                    )
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                progress = {}

                def save_checkpoint(event):
                    progress.update(event)
                    A.atomic(marker, {
                        **pending,
                        "progress": dict(progress)
                    })

                try:
                    with tracking(save_checkpoint), A.credentials(rec):
                        checkpoint("started")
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
                    result=failure_record(exc)
                if progress:
                    result["progress"] = dict(progress)

                if not result["ok"]:
                    result["recovery"] = assess(result, platform)

                A.atomic(marker,result); results[key]=result
                print(key, 'OK' if result['ok'] else result['detail'])
        except AttemptBusy:
            results[key] = {
                "ok": False,
                "detail": (
                    "Publication attempt is currently busy. "
                    "Check its status later."
                ),
                "category": "attempt_busy",
                "retry_allowed": False,
                "requires_verification": True,
            }
            continue
    return results
