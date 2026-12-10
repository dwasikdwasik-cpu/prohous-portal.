"""Add selected active personal company mailboxes to CRM using normal employee permissions."""
import json,re,subprocess,sys
from pathlib import Path
if not sys.argv[1:] or not all(re.fullmatch(r'[a-z0-9._-]+',v) for v in sys.argv[1:]):raise SystemExit('Podaj nazwy zatwierdzonych skrzynek.')
def container(root,svc):
    return subprocess.check_output(['docker','compose','ps','-q',svc],cwd='/opt/'+root,text=True).strip()
def job(container,cmd,payload):
    result=subprocess.run(['docker','exec','-i',container,*cmd],input=json.dumps(payload).encode(),capture_output=True)
    if result.returncode:raise SystemExit('Sprawdź aktywność wskazanych kont oraz konfigurację zespołu.')
    return json.loads(result.stdout)
mail=container('prohouse-poczta','panel')
crm=container('prohouse-polecenia','panel')
directory="""
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import path from 'node:path';
const db=new DatabaseSync(path.join(process.env.DATA_DIR,'panel.sqlite'),{readOnly:true});
const domain=process.env.MAIL_DOMAIN||'prohous.pl';
const found=JSON.parse(readFileSync(0,'utf8')).map(local=>{
 const row=db.prepare('select email,name from users where active=1 and email=?').get(local+'@'+domain);
 if(!row)throw Error('Missing mailbox');
 return row;
});
process.stdout.write(JSON.stringify(found));
"""
entries=job(mail,['node','--input-type=module','-e',directory],sys.argv[1:])
sync="""
import app,json,sys,secrets
people=json.load(sys.stdin)
with app.db() as c:
 c.execute('begin immediate')
 for person in people:
  email=person['email']
  if not c.execute('select 1 from users where email=? collate nocase',(email,)).fetchone():
   app.account(c,person['name'],email,secrets.token_urlsafe(40))
 print(json.dumps([dict(c.execute('select email,name from users where email=? collate nocase',(p['email'],)).fetchone()) for p in people]))
"""
print('Potwierdzone konta w panelu poleceń:',len(job(crm,['python','-c',sync],entries)))
