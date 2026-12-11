"""Install compatible extensions on the existing CRM and mail panel; run both smoke tests and rollback on failure."""
import ast
import sso_keys
import fcntl
import os
import re
import shutil
import subprocess
import tempfile
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from patches import crm_files, mail_files, ROOT

CRM=Path('/opt/prohouse-polecenia')
MAIL=Path('/opt/prohouse-poczta')
SITE=Path('/etc/nginx/sites-enabled/prohouse-polecenia').resolve()
def run(*args,root=CRM):
    return subprocess.check_output(args,cwd=root).decode().strip()
def compose(root,*args):return run('docker','compose',*args,root=root)
def check_http(url,contains):
    with urllib.request.urlopen(url,timeout=6) as r:
        if contains not in r.read():raise OSError('Nieoczekiwana odpowiedź: '+url)
def nginx_config():
    text=SITE.read_text()
    if 'polecenia.prohous.pl' not in text:raise RuntimeError('Sprawdź konfigurację hosta CRM.')
    pat=r'(?im)^(\s*client_max_body_size\s+)(\d+)([kmg]?);'
    amounts=list(re.finditer(pat,text))
    if len(amounts)!=1:raise RuntimeError('Sprawdź limit pliku w konfiguracji Nginx tego hosta.')
    m=amounts[0]
    n=int(m[2])*{'':1,'k':1024,'m':2**20,'g':2**30}[m[3].lower()]
    if n==0 or n>=33*2**20:return text
    return text[:m.start()]+m[1]+'33m;'+text[m.end():]
def replace(target,value):
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as tmp:
        tmp.write(value);tmp.flush()
        os.fchmod(tmp.fileno(), (target.stat().st_mode & 0o777) if target.exists() else 0o644)
    os.replace(tmp.name,target)

def deploy(mail_only=False):
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup=CRM.parent/('prohouse-workflow-backup-'+stamp)
    backup.mkdir(mode=0o700)
    crm={} if mail_only else crm_files(CRM)
    mail=mail_files(MAIL)
    nginx=SITE.read_text() if mail_only else nginx_config()
    jobs=[] if mail_only else [(CRM,'panel',crm),(CRM,'przypomnienia',crm)]
    jobs.append((MAIL,'panel',mail))
    images=[];installed=[];activated=[]
    for root,svc,files in jobs:
        cid=compose(root,'ps','-q',svc)
        if not cid:raise RuntimeError('Usługa nie działa: '+svc)
        old=run('docker','inspect','-f','{{.Image}}',cid)
        tag=run('docker','inspect','-f','{{.Config.Image}}',cid)
        if tag.startswith('sha256:') or '@' in tag or run('docker','image','inspect','-f','{{.Id}}',tag)!=old:
            raise RuntimeError('Obraz usługi nie jest zgodny z tagiem: '+svc)
        live_source='app.py' if root==CRM else 'public/index.html'
        data=subprocess.check_output(['docker','exec',cid,'cat','/app/'+live_source])
        if root==MAIL and (MAIL/'server.mjs').read_bytes()!=subprocess.check_output(['docker','exec',cid,'cat','/app/server.mjs']):
            raise RuntimeError('Źródło aplikacji pocztowej różni się od działającego obrazu.')
        if (root/live_source).read_bytes()!=data:
            if svc!='przypomnienia':
                raise RuntimeError('Źródło i działający kontener różnią się: '+svc+' '+live_source)
            def methods(source):
                return {n.name:ast.dump(n,include_attributes=False) for n in ast.parse(source).body if isinstance(n,ast.FunctionDef)}
            host=methods((root/live_source).read_bytes())
            older=methods(data)
            changed=sorted(k for k in set(host)|set(older) if host.get(k)!=older.get(k))
            print('Różnice między dotychczasowym workerem i panelem (funkcje):',', '.join(changed),flush=True)
            # Retain this service's transport configuration and helpers if its code differs.
            with tempfile.TemporaryDirectory() as work:
                source_root=Path(work)
                (source_root/'app.py').write_bytes(data)
                shutil.copy2(root/'Dockerfile',source_root/'Dockerfile')
                files=crm_files(source_root)
        ident=('crm-' if root==CRM else 'mail-')+svc
        prior='prohouse-workflow-before:'+ident+'-'+stamp
        next_image='prohouse-workflow:'+ident+'-'+stamp
        run('docker','tag',old,prior)
        with tempfile.TemporaryDirectory() as work:
            stage=Path(work)
            instructions=['FROM '+prior]
            for name,value in files.items():
                if name=='Dockerfile':continue
                dest=stage/name;dest.parent.mkdir(exist_ok=True,parents=True);dest.write_text(value);dest.chmod(0o644)
                owner='--chown=node:node ' if root==MAIL else ''
                instructions.append('COPY '+owner+name+' /app/'+name)
            instructions+=['RUN node --check /app/public/mail-desktop-tools.js && node --check /app/public/mail-mobile-menu.js && node --check /app/public/mail-layout.js && node --check /app/public/mail-assign.js && node --check /app/mail-sso.mjs && node --check /app/server.mjs'] if root==MAIL else ['RUN python -m py_compile /app/app.py /app/mailflow.py /app/crm_sso.py']
            (stage/'Dockerfile').write_text('\n'.join(instructions)+'\n')
            run('docker','build','--pull=false','-t',next_image,'.',root=stage)
        if root==CRM and svc=='panel':
            print(run('docker','run','--rm','--network','none','--entrypoint','python','-v',str(ROOT/'check_flow.py')+':/tmp/check_flow.py:ro',next_image,'/tmp/check_flow.py','/app'),flush=True)
            run('docker','exec',cid,'python','-c',"import app,sqlite3; a=app.db(); b=sqlite3.connect('/tmp/wf-backup-"+stamp+".db'); a.backup(b); b.close(); a.close()")
            run('docker','cp',cid+':/tmp/wf-backup-'+stamp+'.db',str(backup/'crm-before.db'))
            run('docker','exec',cid,'rm','/tmp/wf-backup-'+stamp+'.db')
        images.append((root,svc,old,tag,next_image))
    if not mail_only:sso_keys.install(compose(CRM,'ps','-q','panel'),compose(MAIL,'ps','-q','panel'))
    changes={**{CRM/k:v.encode() for k,v in crm.items()},**{MAIL/k:v.encode() for k,v in mail.items()},SITE:nginx.encode()}
    try:
        for index,(target,data) in enumerate(changes.items()):
            if target.is_file() and target.read_bytes()==data:continue
            before=backup/str(index) if target.exists() else None
            if before:shutil.copy2(target,before)
            replace(target,data);installed.append((target,before))
        run('nginx','-t')
        # Activate the CRM and scheduler before publishing the entry point in mail.
        for root,svc,old,tag,nxt in images:
            run('docker','tag',nxt,tag);activated.append((root,svc,old,tag))
            compose(root,'up','-d','--no-deps','--no-build',svc)
        if any(t==SITE for t,b in installed):run('systemctl','reload','nginx')
        for attempt in range(24):
            try:
                check_http('http://127.0.0.1:18754/?view=assign',b'/workflow/form.js')
                check_http('http://127.0.0.1:18754/workflow/form.js',b'data-contact')
                check_http('http://127.0.0.1:3085/',b'/mail-assign.js')
                check_http('http://127.0.0.1:3085/',b'/mail-desktop-tools.js?v=1')
                check_http('http://127.0.0.1:3085/mail-desktop-tools.css',b'#mail-tools-panel')
                check_http('http://127.0.0.1:3085/mail-desktop-tools.js',b'mail-tools-toggle')
                check_http('http://127.0.0.1:3085/mail-mobile-menu.js',b'mobile-mail-menu-toggle')
                check_http('http://127.0.0.1:3085/mail-mobile-menu.css',b'mail-phone')
                check_http('http://127.0.0.1:3085/mail-layout.js',b'appendOlder')
                check_http('http://127.0.0.1:3085/mail-compact.css',b'mail-reading')
                check_http('http://127.0.0.1:3085/mail-assign.js',b'Przypisz polecenie')
                break
            except OSError:
                if attempt==23:raise
                time.sleep(1)
        for root,svc,old,tag,nxt in images:
            cid=compose(root,'ps','-q',svc)
            if run('docker','inspect','-f','{{.State.Running}}',cid)!='true':raise RuntimeError(svc+' nie działa')
        if not mail_only:
            worker=compose(CRM,'ps','-q','przypomnienia')
            print(run('docker','exec',worker,'python','-c',"import app; print('Harmonogram:',app.schedule.__module__,app.now().tzinfo); assert app.schedule.__module__=='mailflow'"),flush=True)
        print('WDROZONE. Kopia poprzedniej wersji:',backup, flush=True)
    except BaseException:
        for target,before in reversed(installed):
            if before:shutil.copy2(before,target)
            else:target.unlink(missing_ok=True)
        for root,svc,old,tag in reversed(activated):
            run('docker','tag',old,tag)
            compose(root,'up','-d','--no-deps','--no-build',svc)
        if any(t==SITE for t,b in installed):run('nginx','-t');run('systemctl','reload','nginx')
        raise
if __name__=='__main__':
    with (CRM/'.workflow-deploy.lock').open('a') as lock:
        if sys.argv[1:] not in ([],['--mail-only']):raise SystemExit('Nieznana opcja wdrożenia.')
        fcntl.flock(lock,fcntl.LOCK_EX);deploy(mail_only=bool(sys.argv[1:]))
