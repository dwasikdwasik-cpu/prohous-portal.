"""Install the private handoff key in the two applications' persistent data volumes."""
import secrets
import subprocess

MAIL_SCRIPT = """
const fs=require('node:fs'),path=require('node:path');
const f=path.join(process.env.DATA_DIR||'/app/data','.wf-sso-v1.key');
if(process.argv[1]==='install'){
  const key=fs.readFileSync(0);
  if(key.length!==32)process.exit(4);
  fs.writeFileSync(f,key,{mode:0o600,flag:'wx'});
} else {
  try { const s=fs.lstatSync(f); if(!s.isFile()||(s.mode&0o077)!==0||s.size!==32)process.exit(4);
    process.stdout.write(fs.readFileSync(f)); }
  catch(e){if(e.code==='ENOENT')process.exit(3);throw e;}
}
"""
CRM_SCRIPT = """
import app,sys,stat
from pathlib import Path
p=Path(app.DB).resolve().with_name('.wf-sso-v1.key')
if sys.argv[1]=='install':
 import os
 v=sys.stdin.buffer.read()
 if len(v)!=32:sys.exit(4)
 with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:f.write(v)
else:
 try:st=p.lstat()
 except FileNotFoundError:sys.exit(3)
 if not stat.S_ISREG(st.st_mode) or st.st_mode&0o077 or st.st_size!=32:sys.exit(4)
 sys.stdout.buffer.write(p.read_bytes())
"""

def install(crm,mail):
    endpoints=[(crm,'python','-c',CRM_SCRIPT),(mail,'node','-e',MAIL_SCRIPT)]
    def invoke(endpoint,op,value=b''):
        cid,*cmd=endpoint
        result=subprocess.run(['docker','exec','-i',cid,*cmd,op],input=value,capture_output=True)
        if op=='read' and result.returncode==3:return None
        if result.returncode or (op=='read' and len(result.stdout)!=32):
            raise RuntimeError('Sprawdź dostęp do prywatnego pliku logowania w kontenerze.')
        return result.stdout
    existing=[invoke(e,'read') for e in endpoints]
    key=next((v for v in existing if v is not None),secrets.token_bytes(32))
    if any(v is not None and not secrets.compare_digest(v,key) for v in existing):
        raise RuntimeError('Konfiguracje logowania usług są rozbieżne.')
    for e,v in zip(endpoints,existing):
        if v is None:invoke(e,'install',key)
    if not all(secrets.compare_digest(invoke(e,'read'),key) for e in endpoints):
        raise RuntimeError('Weryfikacja konfiguracji logowania nie powiodła się.')
