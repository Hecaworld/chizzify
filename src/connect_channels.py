"""Connect publishing accounts with browser OAuth; local Linux workflow.

The administrator configures the Google OAuth desktop client and Meta app once.
Each connection is a local publishing profile, not a hosted multi-user login.
"""
import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode, parse_qs, urlparse

import requests
import envload
import accounts

GOOGLE_SCOPE = 'https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.force-ssl'
META_SCOPE = 'pages_show_list,pages_read_engagement,pages_manage_posts,instagram_basic,instagram_content_publish'
GRAPH = 'https://graph.facebook.com/' + os.getenv('META_GRAPH_VERSION', 'v25.0')


def select(items, heading):
    if not items:
        raise RuntimeError('No eligible publishing destinations were returned for this account.')
    print('\n' + heading)
    for i, item in enumerate(items, 1):
        print(f'  {i}. {item["name"]}')
    while True:
        value = input('Select destination number (or q to cancel): ').strip()
        if value.lower() == 'q':
            raise RuntimeError('Cancelled')
        if value.isdigit() and 1 <= int(value) <= len(items):
            return items[int(value)-1]
        print('Please select one of the listed numbers.')


def browser_code(url_factory, callback_path='/callback'):
    state = secrets.token_urlsafe(32)
    result = {}
    ready = threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            q = urlparse(self.path)
            if q.path != callback_path:
                self.send_error(404)
                return
            params = parse_qs(q.query)
            if not secrets.compare_digest((params.get('state') or [''])[0], state):
                result['error'] = 'Invalid OAuth state.'
            elif params.get('error'):
                result['error'] = params['error'][0]
            else:
                result['code'] = (params.get('code') or [''])[0]
            message = 'Authorization received. Return to the Chizzify terminal.' if result.get('code') else 'Authorization failed. Return to the Chizzify terminal.'
            data = ('<!doctype html><meta charset="utf-8"><title>Chizzify</title><h2>' + html.escape(message) + '</h2>').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            ready.set()
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.timeout = 1
    port = server.server_address[1]
    redirect = f'http://127.0.0.1:{port}{callback_path}'
    try:
        url = url_factory(state, redirect)
        print('\nOpening your browser. If it does not open, visit:\n' + url)
        webbrowser.open(url)
        for _ in range(180):
            if ready.is_set():
                break
            server.handle_request()
        if not ready.is_set():
            raise RuntimeError('Sign-in timed out after three minutes.')
        if not result.get('code'):
            raise RuntimeError('Authorization failed: ' + result.get('error', 'No authorization code'))
        return result['code'], redirect
    finally:
        server.server_close()


def request_json(method, url, **kwargs):
    response = requests.request(method, url, timeout=30, **kwargs)
    if not response.ok:
        try:
            detail = response.json().get('error', {})
            if isinstance(detail, dict):
                detail = detail.get('message', 'Authorization request failed')
        except ValueError:
            detail = 'Authorization request failed'
        raise RuntimeError(f'{response.status_code}: {str(detail)[:180]}')
    return response.json()


def connect_google(config):
    client_id = config.get('YOUTUBE_CLIENT_ID', '')
    client_secret = config.get('YOUTUBE_CLIENT_SECRET', '')
    if not envload.configured_value(client_id) or not envload.configured_value(client_secret):
        raise RuntimeError('Administrator must configure YouTube OAuth client ID and secret once in Setup.')
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    def auth_url(state, redirect):
        return 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode({
            'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code',
            'scope': GOOGLE_SCOPE, 'access_type': 'offline', 'prompt': 'consent',
            'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'})
    code, redirect = browser_code(auth_url)
    token = request_json('POST', 'https://oauth2.googleapis.com/token', data={
        'code': code, 'client_id': client_id, 'client_secret': client_secret,
        'redirect_uri': redirect, 'grant_type': 'authorization_code', 'code_verifier': verifier})
    if not token.get('refresh_token'):
        raise RuntimeError('Google did not issue a refresh token. Revoke prior consent and reconnect.')
    data = request_json('GET', 'https://www.googleapis.com/youtube/v3/channels',
                        params={'part':'snippet','mine':'true','maxResults':50},
                        headers={'Authorization': 'Bearer ' + token['access_token']})
    channel = select([{'id': c['id'], 'name': c['snippet']['title']} for c in data.get('items', [])], 'Your YouTube channels:')
    return {'YOUTUBE_CLIENT_ID': client_id, 'YOUTUBE_CLIENT_SECRET': client_secret,
            'YOUTUBE_REFRESH_TOKEN': token['refresh_token'], 'YOUTUBE_CHANNEL_ID': channel['id']}, channel['name']


def connect_meta(config):
    app_id = config.get('META_APP_ID', '')
    app_secret = config.get('META_APP_SECRET', '')
    if not envload.configured_value(app_id) or not envload.configured_value(app_secret):
        raise RuntimeError('Administrator must configure META_APP_ID and META_APP_SECRET once in chizzify.env.')
    def auth_url(state, redirect):
        return 'https://www.facebook.com/' + os.getenv('META_GRAPH_VERSION','v25.0') + '/dialog/oauth?' + urlencode({
            'client_id': app_id, 'redirect_uri': redirect, 'state': state, 'scope': META_SCOPE,
            'response_type': 'code'})
    code, redirect = browser_code(auth_url)
    short = request_json('GET', GRAPH + '/oauth/access_token', params={
        'client_id': app_id, 'client_secret': app_secret, 'redirect_uri': redirect, 'code': code})['access_token']
    long = request_json('GET', GRAPH + '/oauth/access_token', params={
        'grant_type': 'fb_exchange_token', 'client_id': app_id,
        'client_secret': app_secret, 'fb_exchange_token': short})['access_token']
    data = request_json('GET', GRAPH + '/me/accounts', params={
        'fields':'id,name,access_token,instagram_business_account{id,username}',
        'limit':100, 'access_token':long})
    pages = list(data.get('data', []))
    nxt = (data.get('paging') or {}).get('next')
    for _ in range(10):
        if not nxt:
            break
        data = request_json('GET', nxt)
        pages.extend(data.get('data', []))
        nxt = (data.get('paging') or {}).get('next')
    choices = [{'name':p.get('name','Unnamed Page'), 'page':p} for p in pages if p.get('access_token')]
    selected = select(choices, 'Your Facebook Pages (connected Instagram accounts shown after selection):')
    page = selected['page']
    ig = page.get('instagram_business_account') or {}
    print('Connected Instagram:', '@' + ig.get('username','') if ig.get('id') else 'none eligible')
    use_ig = bool(ig.get('id')) and input('Enable uploads to this Instagram account? [Y/n] ').strip().lower() not in ('n','no')
    return {'FB_PAGE_ID':str(page['id']), 'FB_PAGE_ACCESS_TOKEN':page['access_token'],
            'IG_USER_ID':str(ig['id']) if use_ig else '12345',
            'IG_ACCESS_TOKEN':page['access_token'] if use_ig else '12345'}, selected['name']


def main():
    parser = argparse.ArgumentParser(description='Connect YouTube / Facebook / Instagram publishing profiles')
    parser.add_argument('profile', help='Publishing profile name (letters, numbers, underscores and hyphens)')
    parser.add_argument('--platform', choices=['youtube','meta','both'], default='both')
    args = parser.parse_args()
    path = accounts.profile_path(args.profile)
    if path.exists():
        raise RuntimeError('This profile already exists. Choose a new name or delete the old profile first.')
    config = accounts.read_env()
    credentials = {key:config.get(key,'12345') for key in accounts.KEYS}
    # Never carry a different account's destination credentials into a new profile.
    for key in ('YOUTUBE_REFRESH_TOKEN','YOUTUBE_CHANNEL_ID','FB_PAGE_ID','FB_PAGE_ACCESS_TOKEN','IG_USER_ID','IG_ACCESS_TOKEN'):
        credentials[key] = '12345'
    yt_name = fb_name = ''
    if args.platform in ('youtube','both'):
        updated, yt_name = connect_google(config)
        credentials.update(updated)
    if args.platform in ('meta','both'):
        updated, fb_name = connect_meta(config)
        credentials.update(updated)
    payload = {'credentials': credentials, 'youtube_name': yt_name, 'facebook_page': fb_name}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd,'w') as f:
        json.dump(payload, f)
    accounts.write_env(credentials)
    accounts.select_active(args.profile)
    print('\nConnected and selected publishing profile:', args.profile)
    print('Next time: python chizzify.py accounts use ' + args.profile)
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, requests.RequestException, OSError) as exc:
        print('Connection error:', exc, file=sys.stderr)
        sys.exit(1)
