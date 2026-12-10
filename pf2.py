#!/usr/bin/env python3
"""Instalator numeracji proform dla fluger.prohous.pl."""
from pathlib import Path
import subprocess
import sys
import tempfile

files = {}
files['install.py'] = r'''#!/usr/bin/env python3
"""Install the proforma registry on the existing fluger.prohous.pl VPS."""
import base64
import datetime
import json
import re
import hashlib
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parent
root = Path('/var/www/fluger')
app = root/'app.js'
index = root/'index.html'
cfg = Path('/etc/nginx/sites-enabled/prohouse-fluger-tls').resolve(strict=True)
base = Path('/opt/fluger-numeracja')
state = Path('/var/lib/fluger-numeracja')
unit = Path('/etc/systemd/system/fluger-numeracja.service')
backup = Path('/var/backups/fluger-numeracja')/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
old_sha = 'cae2df9bdb5877eadf252e6994bde65f16ab61b5bacf7bce30b4176b2819e82a'

def run(*args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, **kwargs)

def write_atomic(path, data):
    info=path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp=Path(f.name)
        try:
            os.fchown(f.fileno(),info.st_uid,info.st_gid)
            os.fchmod(f.fileno(),stat.S_IMODE(info.st_mode))
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp,path)

def main():
    if os.getuid()!=0: sys.exit('Uruchom jako administrator VPS.')
    if len(sys.argv)!=2: sys.exit('Podaj konfigurację nabywcy (JSON w base64).')
    buyer=json.loads(base64.urlsafe_b64decode(sys.argv[1]).decode('utf-8'))
    if (set(buyer)!={'name','address','nip','email'} or not all(isinstance(v,str) for v in buyer.values())
        or not buyer['name'].strip() or not buyer['address'].strip() or not re.fullmatch(r'[0-9]{10}',buyer['nip'])):
        sys.exit('Nieprawidłowa konfiguracja nabywcy.')
    old_app=app.read_bytes()
    if hashlib.sha256(old_app).hexdigest()!=old_sha:
        sys.exit('app.js różni się od sprawdzonej wersji. Przerwano przed zmianą.')
    html=index.read_text()
    if html.count('src="app.js"')!=1:
        sys.exit('Nie rozpoznano dołączenia app.js.')
    config=cfg.read_text()
    marker='location / {'
    if (config.count(marker)!=1 or 'server_name fluger.prohous.pl;' not in config or
        'auth_basic_user_file' not in config or 'satisfy any;' not in config or
        'auth_request /_prohouse_fluger_access;' not in config):
        sys.exit('Sprawdź konfigurację dostępu serwisu przed instalacją.')
    snippet=(src/'fluger-numeracja.nginx').read_text()
    new_cfg=config.replace(marker,snippet+'\n'+marker)
    new_html=html.replace('src="app.js"','src="app.js?v=pf-reg-1"')
    # A previous attempt may have staged the program before initializing the database.
    staged = (base.is_dir() and not base.is_symlink() and base.stat().st_uid == 0
              and set(base.iterdir()) == {base/'numbering.py'} and not (base/'numbering.py').is_symlink()
              and (base/'numbering.py').read_bytes() == (src/'numbering.py').read_bytes())
    empty_state = state.is_dir() and not state.is_symlink() and not any(state.iterdir())
    if unit.exists() or (base.exists() and not staged) or (state.exists() and not empty_state) or (Path('/run/fluger-numeracja/http.sock')).exists():
        sys.exit('Istniejąca instalacja lub rejestr wymaga sprawdzenia. Niczego nie zastąpiono.')
    run('nginx','-t')
    with tempfile.TemporaryDirectory() as work:
        candidate=Path(work)/'app.js'
        candidate.write_bytes(old_app)
        run('patch','--batch','--fuzz=0',candidate,src/'app.patch')
        template=candidate.read_text()
        if template.count('__FLUGER_BUYER_CONFIG__')!=1: raise RuntimeError('Brak konfiguracji nabywcy.')
        new_app=template.replace('__FLUGER_BUYER_CONFIG__',json.dumps(buyer,ensure_ascii=True)).encode()
    backup.mkdir(mode=0o700,parents=True)
    for p in (app,index,cfg): shutil.copy2(p,backup/p.name)
    try: pwd.getpwnam('fluger-numeracja')
    except KeyError:
        run('useradd','--system','--user-group','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','fluger-numeracja')
    base.mkdir(mode=0o755,exist_ok=True)
    base.chmod(0o755)
    shutil.copyfile(src/'numbering.py',base/'numbering.py')
    (base/'numbering.py').chmod(0o644)
    run('install','-d','-m','0700','-o','fluger-numeracja','-g','www-data',state)
    run('runuser','-u','fluger-numeracja','--','/usr/bin/python3','-B',base/'numbering.py','--initialize')
    shutil.copyfile(src/'fluger-numeracja.service',unit)
    unit.chmod(0o644)
    try:
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now',unit.name)
        # An invalid date exercises the registry HTTP handler without issuing a production number.
        import time
        sock='/run/fluger-numeracja/http.sock'
        for _ in range(50):
            if Path(sock).is_socket(): break
            time.sleep(.1)
        res=run('curl','-sS','--unix-socket',sock,'-o','/dev/null','-w','%{http_code}',
            '-H','Origin: https://fluger.prohous.pl','-H','Content-Type: application/json',
            '-d','{}','http://localhost/api/proforma-number',capture_output=True,text=True)
        if res.stdout!='400': raise RuntimeError('Test HTTP rejestru nie przeszedł.')
        write_atomic(cfg,new_cfg.encode())
        run('nginx','-t')
        run('systemctl','reload','nginx')
        # With no Basic credentials or client-panel session, both protected locations must reject access.
        for path in ('/','/api/proforma-number'):
            args=['-X','POST','-d','{}','-H','Content-Type: application/json'] if path!='/' else []
            status=run('curl','--noproxy','*','--resolve','fluger.prohous.pl:443:127.0.0.1',
                '-sS','-o','/dev/null','-w','%{http_code}',*args,'https://fluger.prohous.pl'+path,
                capture_output=True,text=True).stdout
            if status not in ('401','403'): raise RuntimeError('Reguły dostępu: '+path+' HTTP '+status)
        if app.read_bytes()!=old_app or index.read_text()!=html:
            raise RuntimeError('Pliki aplikacji zostały zmienione podczas instalacji.')
        write_atomic(app,new_app)
        write_atomic(index,new_html.encode())
    except BaseException:
        if index.read_text()==new_html: write_atomic(index,html.encode())
        if app.read_bytes()==new_app: write_atomic(app,old_app)
        if cfg.read_text()==new_cfg:
            write_atomic(cfg,config.encode())
            run('nginx','-t')
            run('systemctl','reload','nginx')
        run('systemctl','disable','--now',unit.name)
        raise
    print('FLUGER-PF OK: rejestr aktywny; API chronione; pliki produkcyjne zaktualizowane.')
    print('Kopia plikow:',backup)

if __name__=='__main__': main()
'''

files['numbering.py'] = r'''#!/usr/bin/env python3
"""Proforma number registry for fluger.prohous.pl. Run behind the site's authenticated proxy."""
import datetime
import json
import os
import re
import socketserver
import sys
import sqlite3
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path

DATABASE = Path("/var/lib/fluger-numeracja/registry.sqlite3")
SOCKET = Path("/run/fluger-numeracja/http.sock")
ENDPOINT = "/api/proforma-number"
SCHEMA = """
CREATE TABLE IF NOT EXISTS issued (
    serial INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL UNIQUE,
    period TEXT NOT NULL
);
"""


def reserve(database, document_id, issue_date):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True, timeout=15)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT serial, period FROM issued WHERE document_id = ?", (document_id,)).fetchone()
        if row is None:
            period = issue_date[:7].replace("-", "/")
            serial = conn.execute("INSERT INTO issued(document_id, period) VALUES (?, ?)", (document_id, period)).lastrowid
        else:
            serial, period = row
        return f"PF/{period}/F{serial:06d}"


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass  # The authenticated reverse proxy has the access log.

    def do_POST(self):
        if self.path != ENDPOINT:
            return self.respond(404, {"error": "path"})
        if self.headers.get("Origin") != "https://fluger.prohous.pl":
            return self.respond(403, {"error": "origin"})
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, {"error": "content type"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            document_id = data["id"]
            issue_date = data["date"]
            if str(uuid.UUID(document_id)) != document_id or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", issue_date):
                raise ValueError()
            datetime.date.fromisoformat(issue_date)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.respond(400, {"error": "invalid document"})
        try:
            number = reserve(self.server.database, document_id, issue_date)
        except sqlite3.Error:
            return self.respond(503, {"error": "registry unavailable"})
        self.respond(200, {"number": number})


class RegistryServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    if sys.argv[1:] == ["--initialize"]:
        # Reserved for the first installation. Never reset an existing counter.
        fd = os.open(DATABASE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(DATABASE)) as db:
            db.execute(SCHEMA)
        sys.exit(0)
    with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("SELECT serial, document_id, period FROM issued LIMIT 0")

    SOCKET.unlink(missing_ok=True)
    with RegistryServer(str(SOCKET), Handler) as server:
        server.database = DATABASE
        os.chmod(SOCKET, 0o660)
        server.serve_forever()
'''

files['fluger-numeracja.service'] = r'''[Unit]
Description=Rejestr numerow proform dla fluger.prohous.pl
After=local-fs.target

[Service]
Type=simple
User=fluger-numeracja
Group=www-data
StateDirectory=fluger-numeracja
StateDirectoryMode=0700
RuntimeDirectory=fluger-numeracja
RuntimeDirectoryMode=0750
UMask=0077
ExecStart=/usr/bin/python3 -B /opt/fluger-numeracja/numbering.py
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
'''

files['fluger-numeracja.nginx'] = r'''location = /api/proforma-number {
    satisfy any;
    auth_request /_prohouse_fluger_access;
    client_max_body_size 512;
    proxy_set_header Authorization "";
    proxy_set_header Cookie "";
    proxy_pass http://unix:/run/fluger-numeracja/http.sock:/api/proforma-number;
}
'''

files['app.patch'] = r'''--- app.js
+++ app.js
@@ -5,37 +5,168 @@
 function read(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
 const FLUGGER_SELLER={name:'Flügger Poland sp. z o.o.',address:'ul. Rakietowa 20A, 80-298 Gdańsk',nip:'5850205530',email:'kontaktpl@flugger.com'};
 let docs=read('prohous-docs',[]),catalog=[],d; if(!Array.isArray(docs))docs=[];
-function fresh(){const date=today();return {id:crypto.randomUUID(),type:'Faktura pro forma',number:'PF/'+date.slice(0,7).replace('-','/')+'/'+String(docs.length+1).padStart(3,'0'),date,saleDate:date,dueDate:date,payment:'Przelew',bank:'',notes:'',seller:read('prohous-seller',structuredClone(FLUGGER_SELLER)),buyer:{name:'',address:'',nip:'',email:''},items:[]}}
+const PROFORMA = 'Faktura pro forma';
+const DEFAULT_BUYER = __FLUGER_BUYER_CONFIG__;
+function fillDefaultBuyer(doc) {
+    if (!doc.buyerDefaultApplied && !docs.some(saved => saved.id === doc.id)
+            && Object.values(doc.buyer).every(value => !value.trim())) {
+        doc.buyer = structuredClone(DEFAULT_BUYER);
+        doc.buyerDefaultApplied = true;
+    }
+}
+
+const issuedFormat = /^PF\/[0-9]{4}\/(?:0[1-9]|1[0-2])\/F[0-9]{6,}$/;
+const automaticHint = 'Numer zostanie nadany przy zapisie lub podglądzie PDF';
+
+function defaultManualNumber(date) {
+    return 'PF/'+date.slice(0,7).replace('-','/')+'/'+String(docs.length+1).padStart(3,'0');
+}
+
+function historicNumber(doc) {
+    const saved = docs.find(item => item.id === doc.id && item.type === PROFORMA);
+    return saved && !saved.proformaRegistry && !issuedFormat.test(saved.number) ? saved.number : '';
+}
+
+function syncNumberField() {
+    const field = $('[data-doc="number"]');
+    const automatic = d.type === PROFORMA;
+    field.readOnly = automatic;
+    field.required = !automatic;
+    field.placeholder = automatic ? automaticHint : '';
+    if (automatic) d.number = historicNumber(d) || (d.proformaRegistry === true && issuedFormat.test(d.number) ? d.number : '');
+    field.value = d.number;
+}
+
+function rememberWorking() {
+    try { sessionStorage.setItem('prohous-tab-working', JSON.stringify(d)); } catch {}
+    return store('prohous-working', d);
+}
+
+function restoreWorking(doc) {
+    // Separate unsaved work opened in another tab/device. An issued or archived ID means editing that document.
+    if (!docs.some(item => item.id === doc.id) && doc.proformaRegistry !== true) doc.id = crypto.randomUUID();
+    return doc;
+}
+
+async function prepareForIssue(action) {
+    if (!valid()) return;
+    if (d.type !== PROFORMA || historicNumber(d)) return action();
+    const main = $('main'), side = $('aside');
+    if (main.inert) return;
+    main.inert = side.inert = true;
+    try {
+        const response = await fetch('/api/proforma-number', {
+            method: 'POST', credentials: 'same-origin', cache: 'no-store',
+            headers: {'Content-Type': 'application/json'}, signal: AbortSignal.timeout(20000),
+            body: JSON.stringify({id: d.id, date: d.date})
+        });
+        if (!response.ok) throw Error();
+        const {number} = await response.json();
+        if (!issuedFormat.test(number)) throw Error();
+        if (d.proformaRegistry === true && d.number && d.number !== number) {
+            notify('Numer w rejestrze różni się od zapisanego. Skontaktuj się z administratorem.');
+            return;
+        }
+        if (docs.some(other => other.id !== d.id && other.number === number)) {
+            notify('Ten numer ma już inny zapisany dokument. Skontaktuj się z administratorem.');
+            return;
+        }
+        d.number = number;
+        d.proformaRegistry = true;
+        syncNumberField();
+        if (!rememberWorking()) return;
+    } catch {
+        notify('Nie udało się potwierdzić numeru proformy. Sprawdź połączenie i spróbuj ponownie.');
+        return;
+    } finally {
+        main.inert = side.inert = false;
+    }
+    return action();
+}
+
+function updateArchive(action) {
+    return navigator.locks.request('prohous-docs-write', () => {
+        const latest = read('prohous-docs', []);
+        if (!Array.isArray(latest)) return notify('Nie można odczytać zapisanych dokumentów.');
+        return action(latest);
+    }).catch(() => notify('Nie udało się zapisać zmiany w archiwum.'));
+}
+
+function fresh(){const date=today();return {id:crypto.randomUUID(),type:'Faktura pro forma',number:'',date,saleDate:date,dueDate:date,payment:'Przelew',bank:'',notes:'',seller:read('prohous-seller',structuredClone(FLUGGER_SELLER)),buyer:structuredClone(DEFAULT_BUYER),buyerDefaultApplied:true,items:[]}}
 function notify(msg){$('#toast').textContent=msg;$('#toast').style.display='block';clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>$('#toast').style.display='none',3500)}
 function store(key,value){try{localStorage.setItem(key,JSON.stringify(value));return true}catch{notify('Nie można zapisać danych. Pobierz kopię danych.');return false}}
-function changed(){store('prohous-working',d);$('#saveStatus').textContent='Szkic zapisany w przeglądarce'}
+function changed(){if(!rememberWorking())return;$('#saveStatus').textContent='Szkic zapisany w przeglądarce'}
 function line(i){let net=round(i.qty*i.price*(1-i.discount/100));let vat=i.vat==='zw'?0:round(net*Number(i.vat)/100);return {net,vat,gross:round(net+vat)}}
 function totals(){return d.items.reduce((a,i)=>{let l=line(i);for(let k in a)a[k]=round(a[k]+l[k]);return a},{net:0,vat:0,gross:0})}
 function updateTotals(){let t=totals();$('#net').textContent=money(t.net);$('#vat').textContent=money(t.vat);$('#gross').innerHTML=esc(money(t.gross).replace(' zł',''))+' <small>PLN</small>'}
 function showEditor(){ $('#archive').hidden=true;$('#editor').hidden=false;$('#editorNav').classList.add('active');$('#archiveNav').classList.remove('active')}
-function render(){ $$('[data-doc]').forEach(e=>e.value=d[e.dataset.doc]??'');$$('[data-party]').forEach(e=>e.value=d[e.dataset.party][e.dataset.field]??'');renderRows();$('#count').textContent=docs.length;showEditor()}
+function render(){ $$('[data-doc]').forEach(e=>e.value=d[e.dataset.doc]??'');$$('[data-party]').forEach(e=>e.value=d[e.dataset.party][e.dataset.field]??'');syncNumberField();renderRows();$('#count').textContent=docs.length;showEditor()}
 function renderRows(){ $('#rows').innerHTML=d.items.length?d.items.map((i,k)=>`<tr data-index="${k}"><td><input aria-label="Nazwa pozycji ${k+1}" data-item="name" value="${esc(i.name)}"></td><td><input aria-label="Ilość ${k+1}" type="number" min="0.001" step="0.001" data-item="qty" value="${i.qty}"></td><td><input aria-label="Jednostka ${k+1}" data-item="unit" value="${esc(i.unit)}"></td><td><input aria-label="Cena netto ${k+1}" type="number" min="0" step="0.01" data-item="price" value="${i.price}"></td><td><input aria-label="Rabat ${k+1}" type="number" min="0" max="100" step="0.01" data-item="discount" value="${i.discount}"></td><td><select aria-label="VAT ${k+1}" data-item="vat">${['23','8','5','0','zw'].map(v=>`<option value="${v}" ${i.vat===v?'selected':''}>${v==='zw'?'zw.':v+'%'}</option>`).join('')}</select></td><td class="rowgross">${money(line(i).gross)}</td><td><button class="remove" data-remove="${k}" aria-label="Usuń pozycję ${k+1}">×</button></td></tr>`).join(''):'<tr><td colspan="8" class="empty">Dodaj produkt z cennika lub własną usługę, aby zacząć.</td></tr>';updateTotals()}
-$$('[data-doc]').forEach(e=>e.addEventListener('input',()=>{d[e.dataset.doc]=e.value;changed()}));$$('[data-party]').forEach(e=>e.addEventListener('input',()=>{d[e.dataset.party][e.dataset.field]=e.value;changed()}));
+$$('[data-doc]').forEach(e=>e.addEventListener('input',()=>{const key=e.dataset.doc;
+    if (key === 'number' && d.type === PROFORMA) return;
+    const wasProforma = d.type === PROFORMA;
+    d[key]=e.value;
+    if (key === 'type') {
+        if (wasProforma && d.type !== PROFORMA) {
+            d.number = defaultManualNumber(d.date || today());
+            delete d.proformaRegistry;
+        }
+        syncNumberField();
+    }
+    changed()}));$$('[data-party]').forEach(e=>e.addEventListener('input',()=>{d[e.dataset.party][e.dataset.field]=e.value;changed()}));
 $('#rows').addEventListener('input',e=>{let f=e.target.dataset.item;if(!f)return;let k=+e.target.closest('tr').dataset.index;let value=e.target.value;if(['qty','price','discount'].includes(f)){value=Number(value);if(!Number.isFinite(value)||value<0){e.target.setCustomValidity('Wpisz poprawną wartość dodatnią.');return}if(f==='discount'&&value>100){e.target.setCustomValidity('Rabat nie może przekraczać 100%.');return}e.target.setCustomValidity('')}d.items[k][f]=value;e.target.closest('tr').querySelector('.rowgross').textContent=money(line(d.items[k]).gross);updateTotals();changed()});
 $('#rows').addEventListener('click',e=>{let b=e.target.closest('[data-remove]');if(!b)return;d.items.splice(+b.dataset.remove,1);renderRows();changed()});
 $('#add').onclick=()=>{d.items.push({name:'',qty:1,unit:'szt.',price:0,discount:0,vat:'23'});renderRows();changed();$('#rows tr:last-child input').focus()};
 fetch('catalog.json').then(r=>{if(!r.ok)throw Error();return r.json()}).then(v=>{catalog=v;$('#catalogCount').textContent='Flügger 2026 · '+v.length+' produktów'}).catch(()=>notify('Cennik jest niedostępny. Możesz dodać własną pozycję.'));
 $('#search').oninput=()=>{let q=$('#search').value.trim().toLocaleLowerCase('pl');$('#results').hidden=!q;if(!q)return;let list=catalog.map((p,k)=>({...p,k})).filter(p=>(p.name+' '+p.code+' '+p.pack).toLocaleLowerCase('pl').includes(q)).slice(0,35);$('#results').innerHTML=list.length?list.map(p=>`<button data-product="${p.k}"><span>${esc(p.name)}<small>Kod ${esc(p.code)} · ${esc(p.pack)}</small></span><span>${money(p.net)}<small>netto / opak.</small></span></button>`).join(''):'<p>Nie znaleziono produktu. Spróbuj innej nazwy lub dodaj własną pozycję.</p>'};
 $('#results').onclick=e=>{let b=e.target.closest('[data-product]');if(!b)return;let p=catalog[+b.dataset.product];d.items.push({name:p.name+' — '+p.pack+' (kod '+p.code+')',qty:1,unit:'opak.',price:p.net,discount:0,vat:'23'});$('#search').value='';$('#results').hidden=true;renderRows();changed();notify('Dodano produkt do dokumentu')};
-function valid(){for(let e of $$('input,select,textarea'))if(!e.checkValidity()){e.reportValidity();return false}let missing=[];if(!d.number.trim())missing.push('numer dokumentu');if(!d.date||!d.saleDate)missing.push('daty');if(!d.seller.name.trim()||!d.seller.address.trim())missing.push('nazwę i adres sprzedawcy');if(!d.buyer.name.trim()||!d.buyer.address.trim())missing.push('nazwę i adres nabywcy');if(!d.items.length||d.items.some(i=>!i.name.trim()||i.qty<=0))missing.push('pozycje z nazwą i ilością większą od zera');if(missing.length){notify('Uzupełnij: '+missing.join(', ')+'.');return false}return true}
-$('#save').onclick=()=>{if(!valid())return;let copy=structuredClone(d),idx=docs.findIndex(x=>x.id===d.id);let next=structuredClone(docs);if(idx<0)next.unshift(copy);else next[idx]=copy;if(!store('prohous-docs',next))return;docs=next;store('prohous-seller',d.seller);$('#count').textContent=docs.length;$('#saveStatus').textContent='Dokument zapisany';notify('Zapisano dokument')};
+function valid(){for(let e of $$('input,select,textarea'))if(!e.checkValidity()){e.reportValidity();return false}let missing=[];if(d.type !== PROFORMA && !d.number.trim())missing.push('numer dokumentu');
+if(d.type !== PROFORMA && issuedFormat.test(d.number.trim().toUpperCase())){notify('Ta seria numerów jest przeznaczona dla proform. Wpisz inny numer.');return false}if(!d.date||!d.saleDate)missing.push('daty');if(!d.seller.name.trim()||!d.seller.address.trim())missing.push('nazwę i adres sprzedawcy');if(!d.buyer.name.trim()||!d.buyer.address.trim())missing.push('nazwę i adres nabywcy');if(!d.items.length||d.items.some(i=>!i.name.trim()||i.qty<=0))missing.push('pozycje z nazwą i ilością większą od zera');if(missing.length){notify('Uzupełnij: '+missing.join(', ')+'.');return false}return true}
+$('#save').onclick = () => prepareForIssue(() => {
+    const copy = structuredClone(d);
+    return updateArchive(latest => {
+        const idx = latest.findIndex(item => item.id === copy.id);
+        if (idx < 0) latest.unshift(copy);
+        else latest[idx] = copy;
+        if (!store('prohous-docs', latest)) return;
+        docs = latest;
+        store('prohous-seller', copy.seller);
+        $('#count').textContent = docs.length;
+        $('#saveStatus').textContent = 'Dokument zapisany';
+        notify('Zapisano dokument');
+    });
+});
 $('#new').onclick=()=>{if(d.items.length&&!confirm('Utworzyć nowy dokument? Zapisz obecny dokument, jeśli chcesz do niego wrócić.'))return;d=fresh();changed();render()};
 function archive(){showEditor();$('#archive').hidden=false;$('#editor').hidden=true;$('#editorNav').classList.remove('active');$('#archiveNav').classList.add('active');$('#savedList').innerHTML=docs.length?docs.map((x,k)=>`<div><div><strong>${esc(x.number)}</strong><small>${esc(x.buyer.name)} · ${esc(x.date)} · ${esc(x.type)}</small></div><div><button data-open="${k}" class="outline">Otwórz</button> <button data-delete="${k}" class="remove">Usuń</button></div></div>`).join(''):'<p class="empty">Brak zapisanych dokumentów. Utwórz pierwszy dokument i kliknij „Zapisz dokument”.</p>'}
 $('#archiveNav').onclick=archive;$('#editorNav').onclick=showEditor;
-$('#savedList').onclick=e=>{let o=e.target.closest('[data-open]'),r=e.target.closest('[data-delete]');if(o){d=structuredClone(docs[+o.dataset.open]);render();changed()}if(r&&confirm('Usunąć zapisany dokument?')){let next=docs.filter((_,k)=>k!==+r.dataset.delete);if(store('prohous-docs',next)){docs=next;$('#count').textContent=docs.length;archive()}}};
+$('#savedList').onclick=e=>{let o=e.target.closest('[data-open]'),r=e.target.closest('[data-delete]');if(o){d=structuredClone(docs[+o.dataset.open]);render();changed()}if(r&&confirm('Usunąć zapisany dokument?')){
+    const id = docs[+r.dataset.delete].id;
+    updateArchive(latest => {
+        const next = latest.filter(item => item.id !== id);
+        if (store('prohous-docs', next)) { docs = next; $('#count').textContent=docs.length; archive(); }
+    });
+}};
+window.addEventListener('storage', event => {
+    if (event.key !== 'prohous-docs') return;
+    docs = read('prohous-docs', []);
+    $('#count').textContent = docs.length;
+    if (!$('#archive').hidden) archive();
+});
 const fmtDate=v=>v?v.split('-').reverse().join('.'):'—';
 function party(p){return `<strong>${esc(p.name)}</strong><p>${esc(p.address)}${p.nip?'\nNIP: '+esc(p.nip):''}${p.email?'\n'+esc(p.email):''}</p>`}
-function preview(){if(!valid())return;let t=totals(),groups={};d.items.forEach(i=>{let l=line(i);groups[i.vat]??={net:0,vat:0};groups[i.vat].net=round(groups[i.vat].net+l.net);groups[i.vat].vat=round(groups[i.vat].vat+l.vat)});$('#paper').innerHTML=`<div class="paperhead"><strong style="font-size:21px">${esc(d.seller.name)}</strong><span>Wystawiono: ${fmtDate(d.date)}<br>Data sprzedaży: ${fmtDate(d.saleDate)}</span></div><h1>${esc(d.type)}</h1><p>Numer: <strong>${esc(d.number)}</strong></p><div class="paperparties"><div><h3>Sprzedawca</h3>${party(d.seller)}</div><div><h3>Nabywca</h3>${party(d.buyer)}</div></div><table><thead><tr><th>Lp.</th><th>Nazwa</th><th>Ilość / j.m.</th><th>Cena netto</th><th>Rabat</th><th>Netto</th><th>VAT</th><th>Brutto</th></tr></thead><tbody>${d.items.map((i,k)=>{let l=line(i);return `<tr><td>${k+1}</td><td>${esc(i.name)}</td><td>${i.qty} ${esc(i.unit)}</td><td>${money(i.price)}</td><td>${i.discount}%</td><td>${money(l.net)}</td><td>${i.vat==='zw'?'zw.':i.vat+'%'}</td><td>${money(l.gross)}</td></tr>`}).join('')}</tbody></table><div class="papersum">Razem netto: ${money(t.net)}<br>VAT: ${money(t.vat)}<strong>Do zapłaty: ${money(t.gross)}</strong></div><table><thead><tr><th>Stawka VAT</th><th>Podstawa netto</th><th>Kwota VAT</th></tr></thead><tbody>${Object.entries(groups).map(([v,g])=>`<tr><td>${v==='zw'?'zw.':v+'%'}</td><td>${money(g.net)}</td><td>${money(g.vat)}</td></tr>`).join('')}</tbody></table><p><strong>Płatność:</strong> ${esc(d.payment)}<br><strong>Termin:</strong> ${fmtDate(d.dueDate)}${d.bank?'<br><strong>Rachunek:</strong> '+esc(d.bank):''}</p>${d.notes?'<p><strong>Uwagi</strong><br>'+esc(d.notes)+'</p>':''}<div class="paperfoot">${d.type==='Faktura pro forma'?'Faktura pro forma nie jest fakturą VAT.':d.type==='Faktura VAT — projekt'?'Projekt faktury. Dokument nie został wysłany do KSeF.':'Dokument handlowy.'} Waluta: PLN.</div>`;$('#previewDialog').showModal()}
-$('#preview').onclick=preview;$('#previewBottom').onclick=preview;$('#close').onclick=()=>$('#previewDialog').close();$('#print').onclick=()=>{document.title=d.number.replaceAll('/','-')+' — '+d.buyer.name;window.print();document.title='PROHOUS — Dokumenty sprzedaży'};
+function preview(){let t=totals(),groups={};d.items.forEach(i=>{let l=line(i);groups[i.vat]??={net:0,vat:0};groups[i.vat].net=round(groups[i.vat].net+l.net);groups[i.vat].vat=round(groups[i.vat].vat+l.vat)});$('#paper').innerHTML=`<div class="paperhead"><strong style="font-size:21px">${esc(d.seller.name)}</strong><span>Wystawiono: ${fmtDate(d.date)}<br>Data sprzedaży: ${fmtDate(d.saleDate)}</span></div><h1>${esc(d.type)}</h1><p>Numer: <strong>${esc(d.number)}</strong></p><div class="paperparties"><div><h3>Sprzedawca</h3>${party(d.seller)}</div><div><h3>Nabywca</h3>${party(d.buyer)}</div></div><table><thead><tr><th>Lp.</th><th>Nazwa</th><th>Ilość / j.m.</th><th>Cena netto</th><th>Rabat</th><th>Netto</th><th>VAT</th><th>Brutto</th></tr></thead><tbody>${d.items.map((i,k)=>{let l=line(i);return `<tr><td>${k+1}</td><td>${esc(i.name)}</td><td>${i.qty} ${esc(i.unit)}</td><td>${money(i.price)}</td><td>${i.discount}%</td><td>${money(l.net)}</td><td>${i.vat==='zw'?'zw.':i.vat+'%'}</td><td>${money(l.gross)}</td></tr>`}).join('')}</tbody></table><div class="papersum">Razem netto: ${money(t.net)}<br>VAT: ${money(t.vat)}<strong>Do zapłaty: ${money(t.gross)}</strong></div><table><thead><tr><th>Stawka VAT</th><th>Podstawa netto</th><th>Kwota VAT</th></tr></thead><tbody>${Object.entries(groups).map(([v,g])=>`<tr><td>${v==='zw'?'zw.':v+'%'}</td><td>${money(g.net)}</td><td>${money(g.vat)}</td></tr>`).join('')}</tbody></table><p><strong>Płatność:</strong> ${esc(d.payment)}<br><strong>Termin:</strong> ${fmtDate(d.dueDate)}${d.bank?'<br><strong>Rachunek:</strong> '+esc(d.bank):''}</p>${d.notes?'<p><strong>Uwagi</strong><br>'+esc(d.notes)+'</p>':''}<div class="paperfoot">${d.type==='Faktura pro forma'?'Faktura pro forma nie jest fakturą VAT.':d.type==='Faktura VAT — projekt'?'Projekt faktury. Dokument nie został wysłany do KSeF.':'Dokument handlowy.'} Waluta: PLN.</div>`;$('#previewDialog').showModal()}
+$('#preview').onclick=$('#previewBottom').onclick=()=>prepareForIssue(preview);$('#close').onclick=()=>$('#previewDialog').close();$('#print').onclick=()=>{document.title=d.number.replaceAll('/','-')+' — '+d.buyer.name;window.print();document.title='PROHOUS — Dokumenty sprzedaży'};
 $('#backup').onclick=()=>{let blob=new Blob([JSON.stringify({version:1,documents:docs,working:d,seller:d.seller},null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='PROHOUS_kopia_'+today()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 function isDoc(x){return x&&typeof x.id==='string'&&typeof x.number==='string'&&typeof x.type==='string'&&typeof x.date==='string'&&x.seller&&x.buyer&&['seller','buyer'].every(k=>['name','address','nip','email'].every(f=>typeof x[k][f]==='string'))&&Array.isArray(x.items)&&x.items.every(i=>typeof i.name==='string'&&typeof i.unit==='string'&&['qty','price','discount'].every(k=>Number.isFinite(i[k])&&i[k]>=0)&&i.discount<=100&&['23','8','5','0','zw'].includes(i.vat))}
-$('#restore').onchange=async e=>{let f=e.target.files[0];if(!f)return;try{let v=JSON.parse(await f.text());if(v.version!==1||!Array.isArray(v.documents)||!v.documents.every(isDoc)||!isDoc(v.working))throw Error();if(!confirm('Przywrócenie zastąpi obecne dane w przeglądarce. Kontynuować?'))return;if(!store('prohous-docs',v.documents))return;docs=v.documents;d=v.working;store('prohous-working',d);store('prohous-seller',d.seller);render();notify('Przywrócono kopię danych')}catch{notify('Nieprawidłowa kopia danych PROHOUS.')}finally{e.target.value=''}};
-let working=read('prohous-working',null);d=isDoc(working)?working:fresh();
+$('#restore').onchange=async e=>{let f=e.target.files[0];if(!f)return;try{let v=JSON.parse(await f.text());if(v.version!==1||!Array.isArray(v.documents)||!v.documents.every(isDoc)||!isDoc(v.working))throw Error();if(!confirm('Przywrócenie zastąpi obecne dane w przeglądarce. Kontynuować?'))return;await updateArchive(()=>{if(!store('prohous-docs',v.documents))return;docs=v.documents;d=restoreWorking(v.working);fillDefaultBuyer(d);rememberWorking();store('prohous-seller',d.seller);render();notify('Przywrócono kopię danych')})}catch{notify('Nieprawidłowa kopia danych PROHOUS.')}finally{e.target.value=''}};
+let tabWorking = null;
+if (performance.getEntriesByType('navigation')[0]?.type === 'reload') {
+    try { tabWorking = JSON.parse(sessionStorage.getItem('prohous-tab-working')); } catch {}
+}
+const working = read('prohous-working', null);
+d = isDoc(tabWorking) ? tabWorking : isDoc(working) ? restoreWorking(working) : fresh();
+fillDefaultBuyer(d);
+
 // Apply the requested seller to the current draft once; keep archived documents intact.
 if(read('prohous-seller-flugger-v1',false)!==true){d.seller=structuredClone(FLUGGER_SELLER);if(store('prohous-seller',d.seller)&&store('prohous-working',d))store('prohous-seller-flugger-v1',true)}
 render();
'''

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='fluger-proforma-') as tmp:
        folder = Path(tmp)
        for name, content in files.items():
            (folder/name).write_text(content)
        subprocess.run([sys.executable, str(folder/'install.py'), *sys.argv[1:]], check=True)
