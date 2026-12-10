"""Short-lived, browser-bound, single-use login handoff from the company mailbox."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs

MAIL='https://panel.prohous.pl'
CRM='https://polecenia.prohous.pl'
COOKIE='__Host-ph-workflow-state'
def decode(text):
    return base64.urlsafe_b64decode(text+'='*(-len(text)%4))
def verify(token,state,key,now):
    if len(key)!=32 or not state or not re.fullmatch('[a-f0-9]{48}',state):raise ValueError()
    body,dot,sig=token.partition('.')
    if not dot or not re.fullmatch('[A-Za-z0-9_-]{1,2500}',body) or not re.fullmatch('[A-Za-z0-9_-]{43}',sig):raise ValueError()
    if not hmac.compare_digest(hmac.digest(key,body.encode(),'sha256'),decode(sig)):raise ValueError()
    p=json.loads(decode(body))
    if (p.get('v')!=1 or p.get('iss')!=MAIL or p.get('aud')!=CRM or p.get('state')!=state or
        not isinstance(p.get('sub'),str) or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',p['sub']) or
        not isinstance(p.get('id'),str) or not re.fullmatch('[a-f0-9]{40}',p['id']) or
        any(type(p.get(x))!=int for x in ('iat','exp','until')) or type(p.get('primary'))!=bool or
        not now-100<=p['iat']<=now+3 or not now<p['exp']<=p['iat']+90 or p['until']<=now):
        raise ValueError()
    return p
def handle(base,c,env,start,headers):
    path=env['PATH_INFO']
    def reply(status,data='',more=()):
        start(status,[*headers,*more]);return [data.encode()]
    html=[('Content-Type','text/html; charset=utf-8')]
    if path=='/workflow/from-mail' and env['REQUEST_METHOD']=='GET':
        return reply('200 OK','<!doctype html><html lang="pl"><meta charset="utf-8"><title>Otwieranie polecenia</title><script defer src="/workflow/form.js"></script><p>Otwieranie formularza polecenia…</p><noscript><a href="/workflow/sso/start">Przejdź do poleceń</a></noscript></html>',html)
    if path=='/workflow/sso/start' and env['REQUEST_METHOD']=='GET':
        state=secrets.token_hex(24)
        return reply('303 See Other',more=[('Set-Cookie',COOKIE+'='+state+'; Path=/; Max-Age=180; Secure; HttpOnly; SameSite=Lax'),('Location',MAIL+'/workflow/authorize?state='+state)])
    if path!='/workflow/sso/finish' or env['REQUEST_METHOD']!='POST':return reply('404 Not Found')
    cookies=SimpleCookie();cookies.load(env.get('HTTP_COOKIE',''))
    try:
        if env.get('HTTP_ORIGIN')!=MAIL:raise ValueError()
        size=int(env.get('CONTENT_LENGTH') or 0)
        if not 0<size<=4096:raise ValueError()
        fields=parse_qs(env['wsgi.input'].read(size).decode('ascii'),max_num_fields=2)
        state=cookies[COOKIE].value
        key=Path(base.DB).resolve().with_name('.wf-sso-v1.key').read_bytes()
        now=time.time()
        p=verify(fields['assertion'][0],state,key,now)
    except (ValueError,TypeError,KeyError,UnicodeError):
        return reply('403 Forbidden','<meta charset="utf-8"><p>Przejście wygasło. Wróć do poczty i kliknij „Przypisz polecenie”.</p>',html)
    with c:
        c.execute('begin immediate')
        user=c.execute('select id,email from users where email=? collate nocase',(p['sub'],)).fetchone()
        if not user and p['primary']:
            user=c.execute('select id,email from users where admin=1 and email=? collate nocase',(base.ADMIN,)).fetchone()
        if not user:
            return reply('403 Forbidden','<meta charset="utf-8"><p>Ten adres pocztowy nie ma jeszcze konta w panelu poleceń. Administrator może dodać go w zakładce Zespół.</p>',html)
        c.execute('delete from wf_sso_used where expires<=?',(now,))
        if not c.execute('insert or ignore into wf_sso_used(id,expires) values(?,?)',(p['id'],p['exp'])).rowcount:
            return reply('403 Forbidden','To przejście zostało już wykorzystane.',html)
        sid=secrets.token_urlsafe(32)
        c.execute('delete from sessions where expires<=?',(now,))
        if 'session' in cookies:c.execute('delete from sessions where token=?',(cookies['session'].value,))
        c.execute('insert into sessions values(?,?,?,?)',(sid,user['id'],min(now+43200,p['until']),secrets.token_hex(24)))
    return reply('303 See Other',more=[('Set-Cookie','session='+sid+'; Path=/; Secure; HttpOnly; SameSite=Strict'),
        ('Set-Cookie',COOKIE+'=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax'),('Location','/?view=assign')])
