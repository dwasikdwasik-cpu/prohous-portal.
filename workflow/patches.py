from pathlib import Path
import re

ROOT=Path(__file__).resolve().parent
def once(source,marker,replacement):
    if source.count(marker)!=1:raise RuntimeError('Nierozpoznana wersja przy fragmencie: '+marker[:80])
    return source.replace(marker,replacement,1)

def crm_files(root):
    root=Path(root)
    source=(root/'app.py').read_text()
    if 'mailflow.bind(' not in source:
        source=once(source,"if __name__=='__main__':","import mailflow\nmailflow.bind(sys.modules[__name__])\n\nif __name__=='__main__':")
        marker="            if env['REQUEST_METHOD']=='POST':"
        source=once(source,marker,"            if env.get('PATH_INFO','/').startswith('/workflow/'):\n                return mailflow.route(c,u,env,start,headers)\n"+marker)
        source=once(source,"<title>Polecenia • ProHouse</title>",'<title>Polecenia • ProHouse</title><script defer src="/workflow/form.js"></script>')
        # Each worker tick must recheck delayed deliveries against the current task/callback state.
        marker="                for m in c.execute('select * from mail where sent=0 order by rowid').fetchall():"
        source=once(source,marker,marker+"\n                    if not mailflow.eligible(m['k'],c):\n                        with c:c.execute('update mail set sent=2 where k=?',(m['k'],))\n                        continue")
    # A rejected recipient must not keep all later assignments and callbacks in the queue.
    if 'Błąd doręczenia jednego e-maila:' not in source:
        loop="                for m in c.execute('select * from mail where sent=0 order by rowid').fetchall():\n"
        begin=source.index(loop)+len(loop)
        end=source.index('        except Exception as err:',begin)
        body=source[begin:end]
        source=source[:begin]+"                    try:\n"+''.join('    '+line if line.strip() else line for line in body.splitlines(True))+(
            "                    except (smtplib.SMTPException, OSError) as exc:\n"
            "                        print('Błąd doręczenia jednego e-maila:',type(exc).__name__,flush=True)\n"
        )+source[end:]
        source=once(source,'        time.sleep(60)','        time.sleep(max(1,60-time.time()%60))')
    docker=(root/'Dockerfile').read_text()
    if 'COPY mailflow.py crm-form.js ./' not in docker:
        docker=once(docker,'COPY app.py .','COPY app.py .\nCOPY mailflow.py crm-form.js ./')
    return {'app.py':source,'Dockerfile':docker,'mailflow.py':(ROOT/'mailflow.py').read_text(),'crm-form.js':(ROOT/'crm-form.js').read_text()}

def mail_files(root):
    index=(Path(root)/'public/index.html').read_text()
    if '/mail-assign.js' not in index:
        index=once(index,'</head>','<script defer src="/mail-assign.js"></script></head>')
    return {'public/index.html':index,'public/mail-assign.js':(ROOT/'mail-assign.js').read_text()}
