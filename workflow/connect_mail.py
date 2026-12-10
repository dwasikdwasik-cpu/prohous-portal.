"""Persist an isolated SMTP network for the reminders service and mail server, without restarting either."""
import copy
import ipaddress
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime

NAME='prohouse_polecenia_smtp'
ALIAS='mail.prohous.pl'
KEY='workflow_smtp'
CRM=Path('/opt/prohouse-polecenia')
MAIL=Path('/opt/prohouse-poczta')
def run(*a,root=CRM):return subprocess.check_output(a,cwd=root,text=True).strip()
def docker(*a):return run('docker',*a)
def compose(root,*a):return run('docker','compose',*a,root=root)
def plan(root,svc,alias=False):
    base=root/'compose.yaml'
    possible=[root/n for n in ('compose.override.yaml','compose.override.yml','docker-compose.override.yaml','docker-compose.override.yml') if (root/n).is_file()]
    if len(possible)>1:raise RuntimeError('Sprawdź pliki rozszerzające Compose.')
    override=possible[0] if possible else root/'compose.override.yaml'
    if override.exists():
        import yaml
        old=yaml.safe_load(override.read_text()) or {}
    else:old={}
    desired=copy.deepcopy(old)
    current=json.loads(compose(root,'config','--format','json'))
    spec=desired.setdefault('services',{}).setdefault(svc,{})
    nets=spec.get('networks') or {}
    if isinstance(nets,list):nets={n:None for n in nets}
    for n in current['services'][svc].get('networks',{'default':None}):nets.setdefault(n,None)
    network={'aliases':[ALIAS]} if alias else None
    if KEY in nets and nets[KEY]!=network:raise RuntimeError('Nazwa połączenia jest już używana.')
    nets[KEY]=network;spec['networks']=nets
    desired.setdefault('networks',{})[KEY]={'external':True,'name':NAME}
    if override.exists() and desired==old: return override,None
    with tempfile.NamedTemporaryFile(mode='w',suffix='.yaml',dir=root,delete=False) as temp:
        # JSON is a YAML subset. Escape dollars in existing values only as provided by the original override.
        temp.write(json.dumps(desired,ensure_ascii=False,indent=2)+'\n');path=Path(temp.name)
    try:
        candidate=json.loads(compose(root,'-f',str(base),'-f',str(path),'config','--format','json'))
        candidate['networks'].pop(KEY,None)
        candidate['services'][svc]['networks'].pop(KEY,None)
        current['networks'].pop(KEY,None);current['services'][svc]['networks'].pop(KEY,None)
        if candidate!=current:raise RuntimeError('Wyjściowa konfiguracja Compose uległaby dodatkowym zmianom.')
        return override,path.read_bytes()
    finally:path.unlink(missing_ok=True)
def write(path,body):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        tmp.write(body);os.fchmod(tmp.fileno(),0o600)
    os.replace(tmp.name,path)
def net_info():
    ids=docker('network','ls','-q').splitlines()
    info=json.loads(docker('network','inspect',*ids))
    own=next((x for x in info if x['Name']==NAME),None)
    if own:
        if not own['Internal'] or (own.get('Labels') or {}).get('prohouse.purpose')!='task-reminders':
            raise RuntimeError('Istniejąca sieć ma inne przeznaczenie.')
        return False
    occupied=[]
    for x in info:
        for cfg in x['IPAM'].get('Config') or []:
            if cfg.get('Subnet'):occupied.append(ipaddress.ip_network(cfg['Subnet'],strict=False))
    for entry in json.loads(run('ip','-j','route','show','table','all')):
        dst=entry.get('dst','default')
        if dst!='default':
            try:occupied.append(ipaddress.ip_network(dst,strict=False))
            except ValueError:pass
    for candidate in ipaddress.ip_network('10.232.0.0/16').subnets(new_prefix=29):
        if not any(n.version==4 and candidate.overlaps(n) for n in occupied):
            docker('network','create','--internal','--subnet',str(candidate),'--label','prohouse.purpose=task-reminders',NAME)
            return True
    raise RuntimeError('Nie znaleziono wolnej podsieci.')
def main():
    svc=[(MAIL,'mailserver',True),(CRM,'przypomnienia',False)]
    changes=[plan(*entry) for entry in svc]
    added=[];saved=[]
    new=net_info()
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    try:
        for (root,service,alias),(path,data) in zip(svc,changes):
            cid=compose(root,'ps','-q',service)
            networks=json.loads(docker('inspect','--format','{{json .NetworkSettings.Networks}}',cid))
            if NAME not in networks:
                flags=['--alias',ALIAS] if alias else []
                docker('network','connect',*flags,NAME,cid);added.append(cid)
            if alias:
                address=json.loads(docker('inspect','--format','{{json .NetworkSettings.Networks}}',cid))[NAME]['IPAddress']
            if data is not None:
                saved_copy=path.with_name(path.name+'.backup-'+stamp) if path.exists() else None
                if saved_copy:shutil.copy2(path,saved_copy);saved_copy.chmod(0o600)
                write(path,data);saved.append((path,saved_copy))
        tls="""import socket,ssl,os,sys
h=os.environ['SMTP_HOST']; ips=socket.getaddrinfo(h,int(os.environ.get('SMTP_PORT','465')),type=socket.SOCK_STREAM)
assert sys.argv[1] in {v[4][0] for v in ips}, 'DNS SMTP nie wskazuje na serwer w prywatnej sieci'
with socket.create_connection((h,int(os.getenv('SMTP_PORT','465'))),timeout=10) as conn:
 import smtplib
 if int(os.getenv('SMTP_PORT','465'))==465:
  with ssl.create_default_context().wrap_socket(conn,server_hostname=h) as s: assert s.recv(64).startswith(b'220')
 else:
  with smtplib.SMTP(h,int(os.environ['SMTP_PORT']),timeout=10) as s:s.starttls(context=ssl.create_default_context())
print('Prywatny DNS i weryfikacja certyfikatu TLS: OK')
"""
        print(docker('exec',cid,'python','-c',tls,address))
        print('Prywatna trasa SMTP zapisana w konfiguracji obu usług.')
    except BaseException:
        for path,old in reversed(saved):
            if old:shutil.copy2(old,path)
            else:path.unlink(missing_ok=True)
        for cid in reversed(added):docker('network','disconnect',NAME,cid)
        if new:docker('network','rm',NAME)
        raise
if __name__=='__main__':main()
