"""Install invoice preview editing into the current customer portal source."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import urllib.request
from pathlib import Path
import fcntl

source = Path(__file__).resolve().parents[1]
feature_files = ['app/ClientInvoicePreview.tsx', 'lib/invoice-preview-edit.mjs']


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def integrate(page):
    if "import ClientInvoicePreview from './ClientInvoicePreview';" in page:
        require(page.count('<ClientInvoicePreview ') == 1 and 'invoice:d' in page, 'Incomplete invoice preview integration')
        return page
    replacements = [
        ("import DocumentPreview from './DocumentPreview';", "import ClientInvoicePreview from './ClientInvoicePreview';"),
        ('{file:Blob,title:string,filename:string}|null', '{file:Blob,title:string,filename:string,invoice?:Row}|null'),
        ('setPreview({file,title:d.invoice_number', 'setPreview({file,invoice:d,title:d.invoice_number'),
        ('<DocumentPreview file={preview.file}', '''<ClientInvoicePreview key={preview.invoice?.id} invoice={admin&&!previewClientId&&preview.invoice?.category==='faktury'&&preview.invoice.investment_id===selected?preview.invoice:undefined}
    investmentName={inv?.name} invoicesVisible={inv?.client_invoices_visible===true}
    onSaved={async(result,corrected)=>{
      const intakeId=preview.invoice?.source_intake_id;
      setPreview(null);setMessage(result);
      if(corrected&&intakeId)try{await api('/api/invoice-intake/'+intakeId+'/learning',{operation:'confirm'})}catch{result+=' Nie udało się zapamiętać poprawek odczytu.'}
      try{await refresh()}catch{result+=' Odśwież listę, aby zobaczyć zapisane dane.'}
      setMessage(result);
    }} file={preview.file}'''),
    ]
    for old, new in replacements:
        require(page.count(old) == 1, 'Invoice preview source differs at: ' + old[:65])
        page = page.replace(old, new)
    shortcut = """onClick={()=>{setTab('admin');setSearch('')}}>Uzupełnij dane w Zarządzaniu →"""
    if shortcut in page:
        require(page.count(shortcut) == 1, 'Ambiguous management shortcut')
        page = page.replace(shortcut, """onClick={()=>{if(d.category==='faktury'){void openDoc(d,true);return}setTab('admin');setSearch('')}}>{d.category==='faktury'?'Uzupełnij dane w podglądzie':'Uzupełnij dane w Zarządzaniu →'}""")
    return page


def output(*args):
    return subprocess.check_output(args, text=True).strip()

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
    package=Path(sys.argv[0])
    if zipfile.is_zipfile(package):
        with zipfile.ZipFile(package) as archive:
            features={name:archive.read(name) for name in feature_files}
        revision=hashlib.sha256(package.read_bytes()).hexdigest()[:12]
    else:
        features={name:(source/name).read_bytes() for name in feature_files}
        revision=output('git','-C',source,'rev-parse','--short=12','HEAD')
    release='invoice-preview-'+revision
    image=old_image.rsplit(':',1)[0]+':'+release
    page=root/'app/page.tsx'
    changes={page:integrate(page.read_text()).encode()}
    for name in feature_files:
        dest=root/name
        content=features[name]
        require(not dest.exists() or dest.read_bytes()==content or (name=='app/ClientInvoicePreview.tsx' and hashlib.sha256(dest.read_bytes()).hexdigest()=='430383a05401f2ac2a5bdc776b3391b7409353f2dae9b6ff2fe582cc48e8e7fc'),'Istnieje inna wersja '+name)
        changes[dest]=content
    if old_image==image:
        require(all(p.exists() and p.read_bytes()==v for p,v in changes.items()),'Rozbieżność wydania')
        require(active['State']['Health']['Status']=='healthy','Panel wymaga sprawdzenia')
        print('PREVIEW_ALREADY_DEPLOYED',image,flush=True);return
    env=envs[-1]
    existing=env.read_text()
    pattern=r'(?m)^PORTAL_RELEASE=[^\n]*$'
    require(len(re.findall(pattern,existing))==1,'Brak selektora aktywnej wersji panelu')
    changes[env]=re.sub(pattern,'PORTAL_RELEASE='+release,existing).encode()
    backup=Path(tempfile.mkdtemp(prefix='invoice-preview-',dir='/opt/prohouse/backups'))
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
        print('PREVIEW_BUILD_OK',flush=True)
        require(output('docker','ps','-q','--filter','publish=3302')==active_id,'Zmieniła się aktywna usługa')
        switched=True
        subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','120',service],check=True)
        with urllib.request.urlopen('https://klient.prohous.pl/api/health',timeout=20) as r:require(r.status==200,'Test dostępności portalu nie powiódł się')
        latest=json.loads(output('docker','inspect',output('docker','ps','-q','--filter','publish=3302')))[0]
        require(latest['Config']['Image']==image and latest['State']['Health']['Status']=='healthy','Nie potwierdzono nowego obrazu')
        print('PREVIEW_DEPLOYED',image,flush=True)
    except BaseException:
        for path,prior in reversed(list(saved.items())):
            if prior:shutil.copy2(prior,path)
            else:path.unlink(missing_ok=True)
        if switched:subprocess.run([*cmd,'up','-d','--no-deps','--no-build','--wait','--wait-timeout','120',service],check=True)
        raise

if __name__=='__main__':run()
