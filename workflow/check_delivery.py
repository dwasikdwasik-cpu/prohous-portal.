"""Submit one explicitly requested delivery check to the named mailbox via the real worker."""
import subprocess,sys
from pathlib import Path
if len(sys.argv)!=2:raise SystemExit('Podaj adres odbiorcy testu.')
root=Path('/opt/prohouse-polecenia')
worker=subprocess.check_output(['docker','compose','ps','-q','przypomnienia'],cwd=root,text=True).strip()
code="""
import app,re,sys,time
from contextlib import closing
addr=sys.argv[1]
assert re.fullmatch(r'[^\\s@]+@[^\\s@]+\\.[^\\s@]+',addr)
key='delivery-test/mailflow-v1/'+app.day()+'/'+addr
with closing(app.db()) as c,c:
    app.queue(c,key,addr,'Test przypomnień o poleceniach: to jednorazowe sprawdzenie doręczenia z panelu ProHouse. Ta wiadomość nie wymaga odpowiedzi.')
for n in range(45):
    with closing(app.db()) as c:
        sent=c.execute('select sent from mail where k=?',(key,)).fetchone()[0]
    if sent==1:
        print('Serwer SMTP przyjął wiadomość testową.');break
    time.sleep(2)
else:raise SystemExit('Wiadomość testowa pozostaje w kolejce.')
"""
result=subprocess.run(['docker','exec','-i',worker,'python','-',sys.argv[1]],input=code,text=True)
raise SystemExit(result.returncode)
