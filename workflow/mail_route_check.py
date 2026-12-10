"""Read-only SMTP and container-network checks. Never print credentials or message contents."""
import json,subprocess
from pathlib import Path
def run(*a,root):return subprocess.check_output(a,cwd=root,text=True).strip()
def info(root,svc):
    id=run('docker','compose','ps','-q',svc,root=root)
    n=json.loads(run('docker','inspect','--format','{{json .NetworkSettings.Networks}}',id,root=root))
    print(svc,[(name,entry['Aliases']) for name,entry in n.items()])
    return id
crm=Path('/opt/prohouse-polecenia');mail=Path('/opt/prohouse-poczta')
worker=info(crm,'przypomnienia');info(mail,'mailserver')
command="""import os,socket
host=os.environ['SMTP_HOST'];port=int(os.getenv('SMTP_PORT','465'))
print('SMTP route:',host,port)
try:print('SMTP DNS:',socket.gethostbyname_ex(host))
except OSError as e:print('DNS:',type(e).__name__)
"""
print(run('docker','exec',worker,'python','-c',command,root=crm))
