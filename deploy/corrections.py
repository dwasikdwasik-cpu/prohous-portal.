"""Deploy invoice edits without replacing the installed portal or changing the database."""
import fcntl
import json
import os
import re
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

src=Path(__file__).resolve().parents[1]
helper='lib/invoice-preview-edit.mjs'
base_hash='dbc870df17c3cd496cb6a26f5b2af940f1c39b7f24a046a0b98906eab9b41f53'
edits=json.loads((src/'deploy/corrections.json').read_text())

def scoped(block):
    """Match and preserve the additional guards of the per-investment portal."""
    block=re.sub(r"\.eq\('id',(documentId|d\.id)\)",r"\g<0>.eq('investment_id',selected)",block)
    guard='if(scope&&d.investment_id!==scope.investmentId)return;'
    for signature in ['analyzeDocument(d:Row){','saveDocumentDetails(d:Row,f:FormData){\n  ']:
        block=block.replace(signature,signature+guard+('\n  ' if signature.endswith('  ') else ''))
    return block

def plan(root):
    changes={}
    missing=[]
    for name,pairs in edits.items():
        dest=root/name
        text=dest.read_text()
        expected=(src/name).read_text()
        if text!=expected:
            for index,(before,after) in enumerate(pairs):
                if name=='app/page.tsx' and 'function readAndBook(' in before:
                    if scoped(before) in text or scoped(after) in text:
                        before,after=scoped(before),scoped(after)
                if before in after and text.count(after)==1:
                    continue
                if text.count(before)==1:
                    text=text.replace(before,after)
                elif text.count(after)!=1:
                    missing.append(f'{name}[{index}]')
        changes[dest]=text.encode()
    require(not missing,'Nie rozpoznano fragmentów: '+', '.join(missing)+'. Brak zmian na serwerze.')
    dest=root/helper
    update=(src/helper).read_bytes()
    require(hashlib.sha256(dest.read_bytes()).hexdigest()==base_hash or dest.read_bytes()==update,
            'Inna wersja modułu zapisu faktur')
    changes[dest]=update
    return changes

def call(*args):
    return subprocess.check_output(args,text=True).strip()
def require(value,message):
    if not value: raise RuntimeError(message)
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
    changes=plan(root)
    if all(p.read_bytes()==v for p,v in changes.items()):
        require(active['State']['Health']['Status']=='healthy','Panel wymaga sprawdzenia')
        print('CORRECTIONS_ALREADY_INSTALLED',flush=True)
        return
    revision=call('git','-C',src,'rev-parse','--short=12','HEAD')
    require(not call('git','-C',src,'status','--porcelain','--untracked-files=no'),'Zmieniony kod aktualizacji')
    release='correction-'+revision
    image=old.rsplit(':',1)[0]+':'+release
    require(old!=image,'Rozbieżność plików w aktywnym wydaniu')
    require(envs,'Brak pliku konfiguracji wydania')
    env=envs[-1];env_text=env.read_text()
    require(len(re.findall(r'(?m)^PORTAL_RELEASE=.*$',env_text))==1,'Brak selektora wydania')
    changes[env]=re.sub(r'(?m)^PORTAL_RELEASE=.*$','PORTAL_RELEASE='+release,env_text).encode()
    print('CORRECTIONS_PRECHECK_OK',revision,flush=True)
    if '--check' in sys.argv:return
    backup=Path(tempfile.mkdtemp(prefix='invoice-correction-',dir='/opt/prohouse/backups'))
    print('CORRECTIONS_BACKUP',backup,flush=True)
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
            try:
                subprocess.run([*cmd,'build',service],stdout=log,stderr=subprocess.STDOUT,check=True)
            except subprocess.CalledProcessError:
                print('BUILD_FAILED',backup/'build.log',flush=True)
                raise
        subprocess.run(['docker','run','--rm','--network','none','--entrypoint','node',
                        '-v',str(src)+':/verify:ro',image,'--test','/verify/tests/invoice-preview-edit.test.mjs',
                        '/verify/tests/purchase-scan.test.mjs','/verify/tests/invoice-readings.test.mjs',
                        '/verify/tests/invoice-learning.test.mjs','/verify/tests/accounting-status.test.mjs'],
                       stdout=subprocess.DEVNULL,check=True)
        print('CORRECTIONS_BUILD_AND_TEST_OK',flush=True)
        require(call('docker','ps','-q','--filter','publish=3302')==active_id,'W trakcie budowania zmieniła się instancja')
        switch=True
        subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','150',service],check=True)
        with urlopen('https://klient.prohous.pl/api/health',timeout=25) as health:require(health.status==200,'Panel nie odpowiada')
        current=json.loads(call('docker','inspect',call('docker','ps','-q','--filter','publish=3302')))[0]
        require(current['Config']['Image']==image and current['State']['Health']['Status']=='healthy',
                'Nie potwierdzono poprawnego uruchomienia panelu')
        print('CORRECTIONS_DEPLOYED',release,flush=True)
    except BaseException:
        for path,prior in reversed(list(saved.items())):
            if prior:shutil.copy2(prior,path)
            else:path.unlink(missing_ok=True)
        if switch:subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','150',service],check=True)
        raise

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--check-source':
        print('FILES_OK',len(plan(Path(sys.argv[2]))))
    elif sys.argv[1:] in (['--check'],['--deploy']):
        run()
    else:
        raise SystemExit('Użycie: corrections.py --check | --deploy | --check-source KATALOG')
