"""Provision the approved reminders mailbox and configure only its scheduler. Run on the VPS."""
import copy
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
import yaml

CRM=Path('/opt/prohouse-polecenia')
MAIL=Path('/opt/prohouse-poczta')
ROOT=Path(__file__).resolve().parent
SENDER='przypomnienia@prohous.pl'
DST='administrator@prohous.pl'
ENV=CRM/'.workflow-sender.env'
PROVISION="""
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {passwordCheck,passwordHash,encrypt,mailPasswordHash,checkPassword} from '/app/core.mjs';
const {email,password}=JSON.parse(readFileSync(0,'utf8'));
if(email!=='przypomnienia@'+(process.env.MAIL_DOMAIN||'prohous.pl')||!checkPassword(password))throw Error('CONFIG');
const db=new DatabaseSync(path.join(process.env.DATA_DIR,'panel.sqlite'));
db.exec('PRAGMA busy_timeout=10000; BEGIN IMMEDIATE');
try {
 const old=db.prepare('SELECT role,active,password_hash FROM users WHERE email=?').get(email);
 if(old){
   if(old.role!=='employee'||!old.active||!passwordCheck(password,old.password_hash))throw Error('MAILBOX_CONFLICT');
 } else {
   db.prepare("INSERT INTO users(email,name,role,password_hash,mail_secret,mail_hash) VALUES(?,?,'employee',?,?,?)").run(
    email,'Przypomnienia ProHouse',passwordHash(password),encrypt(password,process.env.ENCRYPTION_KEY),mailPasswordHash(password));
   db.prepare('INSERT INTO audit(at,actor,action,target) VALUES(?,?,?,?)').run(new Date().toISOString(),'administrator VPS','create_mailbox',email);
 }
 db.exec('COMMIT');
} catch(e){db.exec('ROLLBACK');throw e;}finally{db.close();}
"""
def result(args,cwd=CRM,input=None):
    return subprocess.run(args,cwd=cwd,input=input,capture_output=True,timeout=140)
def run(*a,cwd=CRM):
    r=result(a,cwd)
    if r.returncode:raise RuntimeError('Polecenie administracyjne nie powiodło się: '+' '.join(str(v) for v in a[:3]))
    return r.stdout.decode().strip()
def compose(root,*args):return run('docker','compose',*args,cwd=root)
def envfile():
    if ENV.exists():
        if ENV.is_symlink() or ENV.stat().st_mode&0o077:raise RuntimeError('Sprawdź uprawnienia konfiguracji nadawcy.')
        vals=dict(line.split('=',1) for line in ENV.read_text().splitlines())
        if set(vals)!={'SMTP_USER','SMTP_FROM','SMTP_PASSWORD'} or vals['SMTP_USER']!=SENDER or vals['SMTP_FROM']!=SENDER:
            raise RuntimeError('Istniejąca konfiguracja nadawcy ma inną zawartość.')
        return vals['SMTP_PASSWORD']
    password=secrets.token_urlsafe(36)+'aA1'
    with os.fdopen(os.open(ENV,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as stream:
        stream.write(f'SMTP_USER={SENDER}\nSMTP_FROM={SENDER}\nSMTP_PASSWORD={password}\n')
        stream.flush();os.fsync(stream.fileno())
    return password
def override(password):
    existing=[CRM/x for x in ('compose.override.yaml','compose.override.yml','docker-compose.override.yaml','docker-compose.override.yml') if (CRM/x).is_file()]
    if len(existing)!=1:raise RuntimeError('Sprawdź rozszerzenie Compose prywatnej sieci.')
    path=existing[0]
    prev=path.read_bytes()
    target=yaml.safe_load(prev)
    svc=target['services']['przypomnienia']
    cfg=json.loads(compose(CRM,'config','--format','json'))
    expected=copy.deepcopy(cfg)
    expected['services']['przypomnienia']['environment'].update(SMTP_USER=SENDER,SMTP_FROM=SENDER,SMTP_PASSWORD=password)
    files=svc.setdefault('env_file',[])
    if not isinstance(files,list):raise RuntimeError('Sprawdź konfigurację plików środowiska.')
    if ENV.name not in files:files.append(ENV.name)
    with tempfile.NamedTemporaryFile(dir=CRM,delete=False,suffix='.yaml') as temp:
        temp.write(json.dumps(target,indent=2).encode()+b'\n')
        temp.flush();temp_name=Path(temp.name)
    try:
        actual=json.loads(compose(CRM,'-f','compose.yaml','-f',str(temp_name),'config','--format','json'))
        if actual!=expected:raise RuntimeError('Sprawdź skuteczną konfigurację nadawcy. Pozostałe usługi muszą zachować dotychczasowe ustawienia.')
        if cfg==expected:return
        backup=path.with_name(path.name+'.before-sender-'+str(time.time_ns()))
        with os.fdopen(os.open(backup,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:f.write(prev)
        os.replace(temp_name,path)
    finally:temp_name.unlink(missing_ok=True)
def ready(mail):
    # A standard DMS refresh creates the virtual user table before the scheduler logs in.
    check="awk -F: -v u=\"$1\" '$1==u {ok=1} END{exit !ok}' /etc/dovecot/userdb"
    return result(['docker','exec',mail,'sh','-c',check,'check',SENDER]).returncode==0
def provision():
    password=envfile()
    panel=compose(MAIL,'ps','-q','panel');mail=compose(MAIL,'ps','-q','mailserver')
    if not panel or not mail:raise RuntimeError('Poczta jest niedostępna.')
    r=result(['docker','exec','-i',panel,'node','--input-type=module','-e',PROVISION],input=json.dumps(dict(email=SENDER,password=password)).encode())
    if r.returncode:
        reason='Adres istnieje z innymi danymi.' if b'MAILBOX_CONFLICT' in r.stderr else 'Sprawdź konfigurację nowej skrzynki na VPS.'
        raise RuntimeError(reason)
    print('Konto nadawcy zapisane w firmowej poczcie.',flush=True)
    if not ready(mail):
        # The panel's usual startup synchronizes its mailbox list with the mail server.
        compose(MAIL,'restart','panel')
        for _ in range(90):
            if ready(mail):break
            time.sleep(2)
        else:raise RuntimeError('Oczekiwanie na rejestrację konta w Dovecot. Ponów po synchronizacji.')
    override(password)
    compose(CRM,'up','-d','--no-deps','--no-build','przypomnienia')
    worker=compose(CRM,'ps','-q','przypomnienia')
    if run('docker','exec',worker,'printenv','SMTP_USER')!=SENDER:raise RuntimeError('Usługa nie przyjęła nowego nadawcy.')
    print('Worker używa oddzielnego nadawcy przez prywatną sieć SMTP.',flush=True)
def test():
    # Normal mail transport, with certificate validation and SMTP authentication.
    subprocess.run([sys.executable,str(ROOT/'verify_runtime.py')],check=True)
    subprocess.run([sys.executable,str(ROOT/'check_delivery.py'),DST],check=True)
def ban_status():
    from ipaddress import ip_address
    worker=compose(CRM,'ps','-q','przypomnienia')
    mail=compose(MAIL,'ps','-q','mailserver')
    network='prohouse_polecenia_smtp'
    n=json.loads(run('docker','inspect','-f','{{json .NetworkSettings.Networks}}',worker))
    ip=str(ip_address(n[network]['IPAddress']))
    for jail in ('dovecot','postfix'):
        lines=run('docker','exec',mail,'fail2ban-client','get',jail,'banip','--with-time').splitlines()
        own=[ln for ln in lines if re.match(re.escape(ip)+r'(?:\s|$)',ln.lstrip())]
        print(jail,own[0] if own else 'worker bez blokady')
if __name__=='__main__':
    with (CRM/'.workflow-deploy.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if sys.argv[1:]==['test']:test()
        elif sys.argv[1:]==['status']:ban_status()
        elif not sys.argv[1:]:provision()
        else:raise SystemExit('Nieznana czynność.')
