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
    if 'COPY crm_sso.py ./' not in docker:
        docker=once(docker,'COPY mailflow.py crm-form.js ./','COPY mailflow.py crm-form.js ./\nCOPY crm_sso.py ./')
    if 'COPY crm-style.css ./' not in docker:
        docker=once(docker,'COPY crm_sso.py ./','COPY crm_sso.py ./\nCOPY crm-style.css ./')
    files={name:(ROOT/name).read_text() for name in ('mailflow.py','crm_sso.py','crm-form.js','crm-style.css')}
    return {'app.py':source,'Dockerfile':docker,**files}

def mail_files(root):
    root=Path(root)
    index=(root/'public/index.html').read_text()
    script='<script defer src="/mail-assign.js?v=workflow-sso-v2"></script>'
    if '/mail-assign.js' in index:
        index,n=re.subn(r'<script defer src="/mail-assign\.js(?:\?[^"]*)?"></script>',lambda _:script,index)
        if n!=1: raise RuntimeError('Sprawdź odwołanie do przycisku w poczcie.')
    else:index=once(index,'</head>',script+'</head>')
    server=(root/'server.mjs').read_text()
    if 'attachWorkflowSSO({app,session,adminEmail,data});' not in server:
        server="import {attachWorkflowSSO} from './mail-sso.mjs';\n"+server
        marker="app.use(express.static(path.join(base,'public')"
        server=once(server,marker,'attachWorkflowSSO({app,session,adminEmail,data});\n'+marker)
    cache="if(path.basename(file)==='index.html')res.setHeader('Cache-Control','no-cache');"
    if cache not in server:
        server=once(server,'setHeaders(res,file){','setHeaders(res,file){'+cache)
    docker=(root/'Dockerfile').read_text()
    if 'COPY --chown=node:node mail-sso.mjs ./' not in docker:
        marker='COPY --chown=node:node public ./public'
        docker=once(docker,marker,'COPY --chown=node:node mail-sso.mjs ./\n'+marker)
    if '/mail-compact.css' not in index:
        index=once(index,'</head>','<link rel="stylesheet" href="/mail-compact.css?v=desk1"><script defer src="/mail-layout.js?v=desk1"></script></head>')
    mobile_tags='<link rel="stylesheet" href="/mail-mobile-menu.css?v=2"><script defer src="/mail-mobile-menu.js?v=2"></script>'
    index=re.sub(r'<link rel="stylesheet" href="/mail-mobile-menu\.css(?:\?[^"]*)?"><script defer src="/mail-mobile-menu\.js(?:\?[^"]*)?"></script>', '', index)
    desktop_tags='<link rel="stylesheet" media="(min-width: 821px)" href="/mail-desktop-tools.css?v=1"><script defer src="/mail-desktop-tools.js?v=1"></script>'
    index=index.replace(desktop_tags,'')
    index=once(index,'</head>',desktop_tags+mobile_tags+'</head>')
    menus={'public/'+name:(ROOT/name).read_text() for name in ('mail-desktop-tools.js','mail-desktop-tools.css','mail-mobile-menu.js','mail-mobile-menu.css')}
    return {**menus,'public/mail-compact.css':(ROOT/'mail-compact.css').read_text(),'public/mail-layout.js':(ROOT/'mail-layout.js').read_text(),'public/index.html':index,'public/mail-assign.js':(ROOT/'mail-assign.js').read_text(),
            'server.mjs':server,'mail-sso.mjs':(ROOT/'mail-sso.mjs').read_text(),'Dockerfile':docker}
