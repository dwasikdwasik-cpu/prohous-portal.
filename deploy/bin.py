"""Publish the issued-invoice module to the existing klient.prohous.pl Compose service."""
import sys, hashlib, runpy
import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

source=Path(__file__).resolve().parents[1]

common=runpy.run_path(str(source/'deploy/issued.py'))
output,sql,require=(common[k] for k in ('output','sql','require'))
migration='supabase/migrations/20261216123000_issued_trash.sql'
ui='app/IssuedInvoices.tsx'

def integrate(text):
    if 'move_prohouse_invoice' in text:
        require('prohouse_issued_trash' in text and 'Przywróć fakturę' in text,'Niepełna aktualizacja')
        return text
    digest=hashlib.sha256(text.encode()).hexdigest()
    if digest.startswith('c523f8b2fd0ee3a0'):
        return (source/ui).read_text()
    require(digest.startswith('1387742fdc267d01'),'Zmieniono formularz. Sprawdź bieżące wydanie.')
    for n,(old,new) in enumerate(json.loads((source/'deploy/issued-ui.json').read_text())):
        require(text.count(old)==1,'Sprawdź fragment formularza '+str(n))
        text=text.replace(old,new,1)
    return text

def verify_sql():
    # A disposable offline cluster. It has no production volumes or credentials.
    image=output('docker','inspect','--format','{{.Image}}','supabase-db')
    setup='''
set -eu
export PATH="$PATH:$(dirname "$(find /usr/lib/postgresql /usr/local/bin -name initdb -type f 2>/dev/null | head -1)")"
d=$(mktemp -d)
initdb -U postgres -A trust --no-locale --encoding=UTF8 -D "$d/data" > /dev/null
pg_ctl -D "$d/data" -l "$d/log" -o "-c listen_addresses='' -k $d" -w start >/dev/null || { tail "$d/log"; exit 1; }
psql -h "$d" -X -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt
'''
    parts=['tests/issued-trash-setup.sql',common['migration'],'tests/issued-trash-mail.sql',
           migration,migration,'tests/issued-trash.sql']
    data='\n'.join((source/p).read_text() for p in parts)
    res=subprocess.run(['docker','run','--rm','--network','none','--user','postgres','-i',
        '--entrypoint','bash',image,'-c',setup],input=data,capture_output=True,text=True,timeout=100)
    if res.returncode or 'TRASH_SQL_TESTS_OK' not in res.stdout:
        print((res.stdout+'\n'+res.stderr)[-1350:],flush=True)
        raise RuntimeError('Testy na danych próbnych nie przeszły')
    print('TRASH_SQL_TESTS_OK',flush=True)

def database_change(commit=False):
    transaction="begin; set local lock_timeout='3s'; set local statement_timeout='15s';\n"
    transaction+=(source/migration).read_text()
    transaction+='''
    do $verify$
    begin
     if to_regprocedure('private.check_issued_invoice_access(uuid,uuid)') is null or
      to_regprocedure('private.is_finance_admin()') is null then raise exception 'Sprawdź uprawnienia';end if;
     if exists(select from pg_proc p join pg_namespace n on n.oid=p.pronamespace
       where n.nspname in ('private','public') and p.proname in
        ('claim_invoice_mail','queue_invoice_mail','prohouse_invoice_history','prohouse_invoice_pdf')
       and p.prosrc ~* 'prohouse_issued_invoices') then raise exception 'Sprawdź zależności bazy';end if;
    end $verify$;
    '''
    sql(transaction+("notify pgrst,'reload schema'; commit;" if commit else 'rollback;'))

def run():
    os.umask(0o077)
    lock=open('/run/lock/prohouse-client-invitations.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    active_id=output('docker','ps','-q','--filter','publish=3302')
    active=json.loads(output('docker','inspect',active_id))[0]
    labels=active['Config']['Labels']
    service=labels['com.docker.compose.service']
    project=labels['com.docker.compose.project']
    require((project,service)==('prohouse-scan-upload','portal'),'Nieoczekiwany projekt Compose')
    cmd=['docker','compose','-p',project]
    envs=[Path(p) for p in labels['com.docker.compose.project.environment_file'].split(',') if p]
    for env in envs: cmd+=['--env-file',str(env)]
    for name in labels['com.docker.compose.project.config_files'].split(','): cmd+=['-f',name]
    def config():return json.loads(output(*cmd,'config','--format','json'))['services']
    old=config()
    root=Path(old[service]['build']['context'])
    require(root==Path('/opt/prohouse-scan-upload') and old[service]['image']==active['Config']['Image'],'Konfiguracja różni się od działającego panelu')
    old_image=old[service]['image']

    revision=output('git','-C',source,'rev-parse','--short=12','HEAD')
    require(not output('git','-C',source,'status','--porcelain','--untracked-files=no'),'Zmieniono kod wydania')
    release='issued-trash-'+revision
    image=old_image.rsplit(':',1)[0]+':'+release
    updated_ui=integrate((root/ui).read_text()).encode()
    changes={root/ui:updated_ui,root/migration:(source/migration).read_bytes()}
    if all(p.exists() and p.read_bytes()==v for p,v in changes.items()):
        require(sql("select to_regprocedure('public.prohouse_issued_trash(uuid)') is not null")=='t','Sprawdź migrację')
        print('TRASH_ALREADY_DEPLOYED',flush=True);return
    require(old_image!=image and not (root/migration).exists(),'Niespójna wersja modułu')
    print('TRASH_UI_OK',revision,flush=True)
    verify_sql()
    database_change()
    print('TRASH_PREFLIGHT_OK',flush=True)
    if sys.argv[1]=='--check':return
    env=envs[-1]
    existing=env.read_text()
    pattern=r'(?m)^PORTAL_RELEASE=[^\n]*$'
    require(len(re.findall(pattern,existing))==1,'Brak selektora aktywnej wersji panelu')
    changes[env]=re.sub(pattern,'PORTAL_RELEASE='+release,existing).encode()
    backup=Path(tempfile.mkdtemp(prefix='issued-invoices-',dir='/opt/prohouse/backups'))
    print('Kopia i dziennik budowania:',backup,flush=True)
    saved={};switched=False
    try:
        for path,data in changes.items():
            if path.exists() and path.read_bytes()==data:continue
            prior=None
            if path.exists():
                prior=backup/str(path).lstrip('/');prior.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,prior)
            saved[path]=prior;path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:f.write(data);tmp=Path(f.name)
            if prior:shutil.copystat(prior,tmp)
            else:tmp.chmod(0o644)
            os.replace(tmp,path)
        updated=config()
        require(updated[service]['image']==image,'Nie wybrano nowego obrazu')
        updated[service]['image']=old_image
        for name,c in updated.items():
            if c.get('environment',{}).get('PORTAL_RELEASE')==release and 'PORTAL_RELEASE' in old[name].get('environment',{}):
                c['environment']['PORTAL_RELEASE']=old[name]['environment']['PORTAL_RELEASE']
        require(updated==old,'Wykryto inną zmianę w konfiguracji usług')
        with (backup/'build.log').open('w') as log:
            subprocess.run([*cmd,'build',service],stdout=log,stderr=subprocess.STDOUT,check=True)
        print('ISSUED_BUILD_OK',flush=True)
        require(output('docker','ps','-q','--filter','publish=3302')==active_id,'Zmieniła się aktywna usługa')
        database_change(True)
        print('TRASH_SCHEMA_READY',flush=True)
        switched=True
        subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','120',service],check=True)
        with urllib.request.urlopen('https://klient.prohous.pl/api/health',timeout=20) as r:require(r.status==200,'Test dostępności portalu nie powiódł się')
        latest=json.loads(output('docker','inspect',output('docker','ps','-q','--filter','publish=3302')))[0]
        require(latest['Config']['Image']==image and latest['State']['Health']['Status']=='healthy','Nie potwierdzono nowego obrazu')
        print('TRASH_DEPLOYED',image,flush=True)
    except BaseException:
        for path,prior in reversed(list(saved.items())):
            if prior:shutil.copy2(prior,path)
            else:path.unlink(missing_ok=True)
        if switched:subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','120',service],check=True)
        raise


if __name__=='__main__':
    if sys.argv[1:] not in (['--check'],['--deploy']):raise SystemExit('Wybierz --check lub --deploy')
    run()
