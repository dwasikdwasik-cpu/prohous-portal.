"""Verify the deployed scheduler and authenticated SMTP transport; sends no message."""
import subprocess
from pathlib import Path
CRM = Path('/opt/prohouse-polecenia')
worker = subprocess.check_output(['docker','compose','ps','-q','przypomnienia'],cwd=CRM,text=True).strip()
if not worker:raise SystemExit('Brak procesu przypomnień.')
script = """
import app, os, ssl, smtplib
with app.db() as c:
    assert c.execute("select 1 from sqlite_master where type='table' and name='wf_call'").fetchone()
    print('Worker aktywny:', app.schedule.__module__, app.now().tzinfo)
port=int(os.getenv('SMTP_PORT','465'))
host=os.environ['SMTP_HOST']
ctx=ssl.create_default_context()
with (smtplib.SMTP_SSL(host,port,context=ctx,timeout=12) if port==465 else smtplib.SMTP(host,port,timeout=12)) as smtp:
    if port!=465: smtp.starttls(context=ctx)
    smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD'])
    assert smtp.noop()[0]==250
print('SMTP TLS i uwierzytelnienie: OK')
"""
proc=subprocess.run(['docker','exec','-i',worker,'python','-'],input=script,text=True)
raise SystemExit(proc.returncode)
