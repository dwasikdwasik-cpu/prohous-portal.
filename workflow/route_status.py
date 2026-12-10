"""Report only the delivery worker's own connection status, without messages or credentials."""
import json,re,subprocess
from pathlib import Path
import ipaddress
network='prohouse_polecenia_smtp'
def cmd(*a,cwd=None):
    return subprocess.run(a,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=22)
def container(root,svc):
    result=cmd('docker','compose','ps','-q',svc,cwd='/opt/'+root)
    result.check_returncode()
    return result.stdout.strip()
def address(cid):
    result=cmd('docker','inspect','--format','{{json .NetworkSettings.Networks}}',cid)
    result.check_returncode()
    return str(ipaddress.ip_address(json.loads(result.stdout)[network]['IPAddress']))
worker=container('prohouse-polecenia','przypomnienia')
mail=container('prohouse-poczta','mailserver')
a,b=address(worker),address(mail)
print('SMTP private addresses',a,b,flush=True)
j=cmd('docker','exec',mail,'fail2ban-client','status')
jails=re.search(r'Jail list:\s*(.*)',j.stdout)
if jails:
    for jail in jails[1].strip().split(','):
        jail=jail.strip()
        if not re.fullmatch(r'[\w-]+',jail):continue
        ban=cmd('docker','exec',mail,'fail2ban-client','get',jail,'banip')
        print('Reminders IP blocked in',jail,':',a in ban.stdout.split())
recent=cmd('docker','logs','--since','1h',mail)
records=[s.lower() for s in recent.stdout.splitlines() if a+']' in s or ' '+a+' ' in s]
print('Recent connection records',len(records),'auth errors',sum(any(k in s for k in ('authentication failed','auth failed','authentication failure','password mismatch')) for s in records),flush=True)
print(cmd('docker','exec',worker,'python','-c',"""import socket,ssl,os
h=os.environ['SMTP_HOST'];p=int(os.getenv('SMTP_PORT','465'))
print('Resolved:',socket.gethostbyname_ex(h)[2],flush=True)
try:
 with socket.create_connection((h,p),timeout=4) as c:
  print('TCP connected',flush=True)
  if p==465:
   with ssl.create_default_context().wrap_socket(c,server_hostname=h) as s:print('TLS verified, greeting',s.recv(100)[:3])
except OSError as e:print('Connect result:',type(e).__name__)
""").stdout.strip())
