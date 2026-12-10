"""End-to-end workflow checks using disposable SQLite data and no outgoing mail."""
import io
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from email.message import EmailMessage
from email import policy

def check():
    import app as a
    import mailflow as f
    a.init()
    with a.db() as c:
        people=c.execute('select * from users order by id').fetchall()
        manager,agent=people[0],people[1]
        a.account(c,'Other','other@example.test','A-strong-test-password')
        other=c.execute("select * from users where email='other@example.test'").fetchone()
        for u in (manager,agent,other):
            c.execute('insert into sessions values(?,?,?,?)',('test-'+str(u['id']),u['id'],9999999999,'samplecsrf'))
        c.commit()
    def request(user,method,path,query='',body=b'',content='application/x-www-form-urlencoded',additional=None):
        result=[]
        env={'REQUEST_METHOD':method,'PATH_INFO':path,'QUERY_STRING':query,
             'CONTENT_LENGTH':str(len(body)),'CONTENT_TYPE':content,'wsgi.input':io.BytesIO(body),
             'HTTP_ORIGIN':a.URL,'HTTP_REFERER':a.URL+'/', 'HTTP_HOST':'polecenia.prohous.pl',
             'HTTP_COOKIE':('session=test-'+str(user['id'])) if user else ''}
        env.update(additional or {})
        out=b''.join(a.app(env,lambda status,h:result.extend([status,dict(h)])))
        return result[0][:3],result[1],out
    # Run a normal mail-to-CRM handoff for both an employee and the designated administrator.
    import base64,hmac,json,secrets,time
    import crm_sso
    key=secrets.token_bytes(32)
    Path(a.DB).with_name('.wf-sso-v1.key').write_bytes(key)
    assert request(None,'GET','/workflow/from-mail')[0]=='200'
    for email,primary,expected in [(agent['email'],False,agent),('mail-admin@example.test',True,manager)]:
        status,headers,_=request(None,'GET','/workflow/sso/start')
        assert status=='303'
        state=headers['Location'].split('state=')[1]
        browser_cookie=headers['Set-Cookie'].split(';')[0]
        now=int(time.time())
        payload=dict(v=1,iss=crm_sso.MAIL,aud=crm_sso.CRM,sub=email,primary=primary,state=state,
                     id=secrets.token_hex(20),iat=now,exp=now+90,until=now+3600)
        enc=lambda v:base64.urlsafe_b64encode(v).rstrip(b'=')
        body=enc(json.dumps(payload).encode())
        token=body+b'.'+enc(hmac.digest(key,body,'sha256'))
        with a.db() as c:
            ct=c.execute('select count(*) from sessions where uid=?',(expected['id'],)).fetchone()[0]
        status,headers,_=request(None,'POST','/workflow/sso/finish',body=urlencode({'assertion':token}).encode(),
                                 additional={'HTTP_ORIGIN':crm_sso.MAIL,'HTTP_COOKIE':browser_cookie})
        assert status=='303' and headers['Location']=='/?view=assign'
        with a.db() as c:
            assert c.execute('select count(*) from sessions where uid=?',(expected['id'],)).fetchone()[0]==ct+1
    def send(user,p,status='303',offer=None):
        import secrets
        p={'csrf':'samplecsrf','nonce':secrets.token_hex(18),**p}
        if offer is None:
            resp=request(user,'POST','/workflow/save',body=urlencode(p).encode())
        else:
            envelope=EmailMessage(policy=policy.SMTP);envelope.make_mixed()
            envelope.set_type('multipart/form-data')
            for k,v in p.items():
                item=EmailMessage();item.set_content(str(v));item.replace_header('Content-Type','text/plain; charset=utf-8')
                item.add_header('Content-Disposition','form-data',name=k)
                payload=str(v).encode();item.set_payload(payload);envelope.attach(item)
            part=EmailMessage();part.set_content(offer,maintype='application',subtype='octet-stream')
            part.add_header('Content-Disposition','form-data',name='offer_file',filename='Oferta próbna.pdf');envelope.attach(part)
            raw=envelope.as_bytes().split(b'\r\n\r\n',1)[1]
            resp=request(user,'POST','/workflow/save',body=raw,content=str(envelope['Content-Type']))
        assert resp[0]==status,(status,resp[0],resp[2][:600])
        return resp
    tz=ZoneInfo('Europe/Warsaw')
    moment=lambda d,h,m=0:datetime(2026,12,d,h,m,tzinfo=tz)
    def tick(d,h,m=0):
        with patch.object(a,'now',return_value=moment(d,h,m)),a.db() as c:
            a.schedule(c)
            return list(c.execute('select k,recipient from mail order by k'))
    with patch.object(a,'now',return_value=moment(10,8)):
        p={'action':'assign','assignee':agent['email'],'title':'Przygotuj wycenę','start':'2026-12-11','due':'2026-12-12','with_client':'1','phone':'123456789','contact_on':'2026-12-09','callback':'2026-12-11','nonce':'a'*36}
        send(manager,p);send(manager,p)
        send(manager,{**p,'nonce':'b'*36,'due':'2026-12-01'},'400')
        send(agent,{**p,'assignee':manager['email'],'nonce':'c'*36},'400')
        send(manager,{'action':'create_client'}) # every contact detail is optional
        with a.db() as c:
            assert c.execute('select count(*) from tasks').fetchone()[0]==1
            assert c.execute('select owner from wf_call').fetchone()[0]==manager['id']
        assert request(manager,'GET','/','view=assign')[0]=='200'
        assert 'Kontakt z klientem' in request(manager,'GET','/','view=assign')[2].decode()
        assert '123456789' in request(agent,'GET','/','view=client&client=1')[2].decode()
        assert request(other,'GET','/','view=client&client=1')[0]=='400'
    assert not any(x[0].startswith(('task/','call/')) for x in tick(11,6,59))
    m=dict(tick(11,7))
    assert m['task/1/2026-12-11']==agent['email'] and m['call/1/2026-12-11']==manager['email']
    assert len(tick(11,7,1))==len(m)
    with patch.object(a,'now',return_value=moment(11,12)):
        send(agent,{'action':'report','id':'1'})
        send(agent,{'action':'approve','id':'1'},'400')
        send(manager,{'action':'return','id':'1','note':'Uzupełnij dokument'})
        send(agent,{'action':'report','id':'1','note':'Gotowe'})
    m=dict(tick(12,7))
    assert m['approval/1/2026-12-12']==manager['email'] and m['task/1/2026-12-12']==agent['email']
    with patch.object(a,'now',return_value=moment(12,11)):
        send(manager,{'action':'approve','id':'1'})
        send(manager,{'action':'call_done','client_id':'1','call':'1','note':'Rozmowa odbyta','contact_on':'2026-12-12','callback':'2026-12-14'})
        send(agent,{'action':'offer','client_id':'1','sent_on':'2026-12-11'},'400')
        send(agent,{'action':'offer','client_id':'1','sent_on':'2026-12-11'},offer=b'%PDF-1.7 first')
        send(agent,{'action':'offer','client_id':'1','sent_on':'2026-12-12'},offer=b'%PDF-1.7 second')
        for u in(manager,agent):
            assert request(u,'GET','/workflow/offer/1')[2]==b'%PDF-1.7 first'
        assert request(other,'GET','/workflow/offer/1')[0]=='404'
        assert request(None,'GET','/workflow/offer/1')[0]=='401'
        with a.db() as c:
            assert not f.eligible('task/1/2026-12-12',c)
            assert not f.eligible('call/1/2026-12-12',c)
            rev=str(c.execute('select rev from wf_client where id=1').fetchone()[0])
        send(agent,{'action':'stage','client_id':'1','rev':rev,'stage':'Klient zrezygnował'},'400')
        send(agent,{'action':'stage','client_id':'1','rev':rev,'stage':'Klient zrezygnował','note':'Zakres poza budżetem'})
        send(agent,{'action':'stage','client_id':'1','rev':rev,'stage':'Rozmowy w toku'},'400')
        send(agent,{'action':'callback','client_id':'1','callback':'2026-12-14'},'400')
    m=dict(tick(14,7))
    assert not any(k.endswith('2026-12-14') for k in m)
    with a.db() as c:
        assert c.execute('select count(*) from wf_offer').fetchone()[0]==2
        assert 'Zakres poza budżetem' in c.execute('select reason from clients where id=1').fetchone()[0]
    a.init()
    print('OK: mailbox form, assignment, dates, optional contacts, ownership, approval and return, 07:00, retries, callback, stages, private offer files.')

if __name__=='__main__':
    import sys
    if len(sys.argv)>1:sys.path.insert(0,sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(DATABASE=str(Path(tmp)/'test.sqlite'),ADMIN_EMAIL='manager@example.test',STAFF_EMAIL='agent@example.test',ADMIN_PASSWORD='a-safe-sample-password',KAROLINA_PASSWORD='b-safe-sample-password')
        check()
