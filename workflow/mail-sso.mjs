import {createHmac, randomBytes} from 'node:crypto';
import {readFileSync} from 'node:fs';
import path from 'node:path';

export function workflowToken({user, session, adminEmail, state, key, time = Math.floor(Date.now()/1000)}) {
  if (key.length !== 32) throw new Error('Niepoprawna konfiguracja logowania do CRM.');
  const payload = {
    v: 1, iss:'https://panel.prohous.pl', aud:'https://polecenia.prohous.pl', sub:user.email.toLowerCase(),
    primary:user.role==='admin' && user.email.toLowerCase()===adminEmail.toLowerCase(),
    state, iat:time, exp:time+90, until:Math.floor(session.expires/1000),
    id:randomBytes(20).toString('hex')
  };
  const encoded = Buffer.from(JSON.stringify(payload)).toString('base64url');
  return encoded+'.'+createHmac('sha256',key).update(encoded).digest('base64url');
}

export function attachWorkflowSSO({app,session,adminEmail,data}) {
  app.get('/workflow/authorize',session,(req,res)=>{
    const state=req.query.state;
    if (typeof state!=='string' || !/^[a-f0-9]{48}$/.test(state)) return res.sendStatus(400);
    // Always use the signed-in person. The mailbox selector is a delegated reading context.
    const token=workflowToken({user:req.user,session:req.session,adminEmail,state,key:readFileSync(path.join(data,'.wf-sso-v1.key'))});
    const nonce=randomBytes(18).toString('base64url');
    res.set({'Cache-Control':'private, no-store','Referrer-Policy':'origin',
      'Content-Security-Policy':"default-src 'none'; script-src 'nonce-"+nonce+"'; form-action https://polecenia.prohous.pl; frame-ancestors 'none'; base-uri 'none'"});
    return res.type('html').send(`<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Przejście do poleceń</title><form method="post" action="https://polecenia.prohous.pl/workflow/sso/finish"><input type="hidden" name="assertion" value="${token}"><button>Przejdź do poleceń</button></form><script nonce="${nonce}">document.forms[0].submit()</script></html>`);
  });
}
