"""Install the OCR update on the existing portal, retaining the current image for rollback."""
import fcntl
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

src=Path(__file__).resolve().parents[1]
integrate=runpy.run_path(str(src/'deploy/purchase-integration.py'))['integrate']
migration='supabase/migrations/20261210190000_invoice_intake_purchase_scan.sql'
new_files=['lib/native-purchase-scan.mjs','lib/purchase-text.mjs','app/PurchaseScanDetails.tsx','app/PurchaseBackfill.tsx','app/api/document/[id]/scan/route.ts',migration]
intake='app/api/invoice-intake/[id]/read/route.ts'
changed=['app/page.tsx','app/ClientInvoicePreview.tsx','app/api/drive/sync/route.ts']
def call(*args):
    return subprocess.check_output(args,text=True).strip()
def require(value,message):
    if not value: raise RuntimeError(message)
def sql(statement):
    return subprocess.check_output(['docker','exec','-i','supabase-db','psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres'],input=statement,text=True).strip()
def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data);tmp=Path(f.name)
    if path.exists(): shutil.copystat(path,tmp)
    else: tmp.chmod(0o644)
    os.replace(tmp,path)
def run():
    os.umask(0o077)
    lock=open('/run/lock/prohouse-client-invitations.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    active_id=call('docker','ps','-q','--filter','publish=3302')
    active=json.loads(call('docker','inspect',active_id))[0]
    labels=active['Config']['Labels']
    service=labels['com.docker.compose.service']
    project=labels['com.docker.compose.project']
    require((project,service)==('prohouse-scan-upload','portal'),'Nie rozpoznano instancji portalu')
    envs=[Path(p) for p in labels['com.docker.compose.project.environment_file'].split(',') if p]
    cmd=['docker','compose','-p',project]
    for e in envs: cmd.extend(['--env-file',str(e)])
    for path in labels['com.docker.compose.project.config_files'].split(','): cmd.extend(['-f',path])
    conf=json.loads(call(*cmd,'config','--format','json'))['services'][service]
    root=Path(conf['build']['context']);old=conf['image']
    require(root==Path('/opt/prohouse-scan-upload') and old==active['Config']['Image'],'Niezgodna aktywna wersja')
    revision=call('git','-C',src,'rev-parse','--short=12','HEAD')
    release='purchase-'+revision
    image=old.rsplit(':',1)[0]+':'+release
    changes={root/p:integrate(p,(root/p).read_text()).encode() for p in changed}
    for p in new_files+[intake]:
        target=root/p
        if target.exists() and target.read_bytes()!=(src/p).read_bytes():
            if p==intake:
                old_content=target.read_text()
                require("readDigitalInvoice" in old_content and "stageScan" in old_content or 'scanPurchase' in old_content,'Nierozpoznana wersja importu skanów')
            else:
                require(old.rsplit(':',1)[-1].startswith('purchase-'),'Istnieje inny plik '+p)
        changes[target]=(src/p).read_bytes()
    dockerfile=root/conf['build'].get('dockerfile','Dockerfile')
    script=dockerfile.read_text()
    ident='# ProHouse purchase OCR runtime'
    if ident not in script:
        user=active['Config'].get('User') or 'root'
        require(re.fullmatch(r'[A-Za-z0-9_:.\-]+',user),'Nieznana konfiguracja użytkownika obrazu')
        script+='\n'+ident+'\nUSER root\nRUN if command -v apk >/dev/null; then apk add --no-cache poppler-utils tesseract-ocr tesseract-ocr-data-pol; else apt-get update && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-pol && rm -rf /var/lib/apt/lists/*; fi\nUSER '+user+'\n'
    changes[dockerfile]=script.encode()
    env=envs[-1];env_text=env.read_text()
    require(len(re.findall(r'(?m)^PORTAL_RELEASE=.*$',env_text))==1,'Brak selektora wydania')
    changes[env]=re.sub(r'(?m)^PORTAL_RELEASE=.*$','PORTAL_RELEASE='+release,env_text).encode()
    if old==image and all(p.exists() and p.read_bytes()==v for p,v in changes.items()):
        print('OCR_ALREADY_DEPLOYED',flush=True);return
    backup=Path(tempfile.mkdtemp(prefix='purchase-ocr-',dir='/opt/prohouse/backups'))
    print('OCR_BACKUP',backup,flush=True)
    saved={};switch=False
    try:
        for path,data in changes.items():
            if path.exists() and path.read_bytes()==data:continue
            prior=None
            if path.exists():
                prior=backup/str(path).lstrip('/');prior.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,prior)
            saved[path]=prior
            atomic(path,data)
        require(json.loads(call(*cmd,'config','--format','json'))['services'][service]['image']==image,'Nie wybrano nowej wersji obrazu')
        with (backup/'build.log').open('w') as log:
            subprocess.run([*cmd,'build',service],stdout=log,stderr=subprocess.STDOUT,check=True)
        for command in [['tesseract','--list-langs'],['pdftoppm','-v']]:
            out=subprocess.run(['docker','run','--rm','--network','none','--entrypoint',command[0],image,*command[1:]],capture_output=True,text=True,check=True)
            if command[0]=='tesseract':require('pol' in out.stdout.split(),'Brak danych OCR w języku polskim')
        require(call('docker','ps','-q','--filter','publish=3302')==active_id,'W trakcie budowania zmieniła się instancja')
        sql((src/migration).read_text());print('OCR_BUILD_AND_SCHEMA_OK',flush=True)
        switch=True
        subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','150',service],check=True)
        with urlopen('https://klient.prohous.pl/api/health',timeout=25) as health:require(health.status==200,'Panel nie odpowiada')
        print('OCR_DEPLOYED',release,flush=True)
    except BaseException:
        for path,prior in reversed(list(saved.items())):
            if prior:shutil.copy2(prior,path)
            else:path.unlink(missing_ok=True)
        if switch:subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','150',service],check=True)
        raise
def status():
    print(sql("""select coalesce(purchase_scan->'details'->>'kind','oczekuje'),
      count(*) as dokumenty,
      count(*) filter(where purchase_scan is not null and
        nullif(purchase_scan->'values'->>'invoice_number','') is not null
        and nullif(purchase_scan->'values'->>'invoice_date','') is not null
        and nullif(purchase_scan->'values'->>'gross_amount','') is not null
        and nullif(purchase_scan->'values'->>'supplier','') is not null) as cztery_pola
      from public.documents where category in ('faktury','platnosci') and deleted_at is null
      group by 1 order by 1"""))
if __name__=='__main__':
    if sys.argv[1:]==['--status']:status()
    elif not sys.argv[1:]:run()
    else:raise SystemExit('Użycie: purchase-release.py [--status]')
