"""Assignment, contact history, callbacks and offer files for the ProHouse CRM."""
import crm_sso
import hmac
import mimetypes
import re
import secrets
from contextlib import closing
from datetime import date
from email import policy
from email.parser import BytesParser
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode

STAGES = ['Nowy klient', 'Rozmowy w toku', 'Oferta wysłana', 'Klient się zastanawia', 'Oferta przyjęta', 'Umowa wstępna podpisana', 'Klient zrezygnował', 'Kontakt zakończony']
CLOSED = {'Umowa wstępna podpisana','Klient zrezygnował','Kontakt zakończony','Oferta odrzucona'}
MAX_FILE = 32 * 1024 * 1024
TASKS = """select t.*,x.creator,x.starts,x.reported,x.report_note,x.client,x.source,x.created,
 u.email as recipient,p.email as issuer from tasks t join wf_task x on x.id=t.id
 join users u on u.id=t.uid join users p on p.id=x.creator"""
CLIENTS = """select c.*,x.email,x.phone,x.last_contact,x.rev from clients c join wf_client x on c.id=x.id"""
ACCESS = """(? or c.uid=? or exists(select 1 from wf_task w join tasks t on t.id=w.id
 where w.client=c.id and (w.creator=? or t.uid=?)) or exists(select 1 from wf_call b where b.client=c.id and b.owner=?))"""

def E(x): return escape(str(x if x is not None else ''),quote=True)
def stamp(): return base.now().isoformat(timespec='seconds')
def today(): return base.day()
def need(value,message):
    if not value: raise ValueError(message)
    return value
def field(p,k,n=2000):
    v=str(p.get(k,'')).strip()
    if len(v)>n: raise ValueError('Skróć wartość pola.')
    return v
def dt(s,required=True):
    if not s and not required:return ''
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s or ''):raise ValueError('Wybierz prawidłową datę.')
    try: return date.fromisoformat(s).isoformat()
    except ValueError: raise ValueError('Wybierz prawidłową datę.') from None
def who(u):return (u['admin'],u['id'],u['id'],u['id'],u['id'])
def client(c,u,i):
    return need(c.execute(CLIENTS+' where c.id=? and '+ACCESS,(i,*who(u))).fetchone(),'Karta klienta jest niedostępna.')
def task(c,u,i):
    return need(c.execute(TASKS+' where t.id=? and (? or t.uid=? or x.creator=?)',(i,u['admin'],u['id'],u['id'])).fetchone(),'Polecenie jest niedostępne.')
def event(c,u,msg,cid=None):
    base.log(c,u['id'],msg)
    if cid:c.execute('insert into wf_event(client,actor,stamp,msg) values(?,?,?,?)',(cid,u['id'],stamp(),msg))
def init():
    legacy_init()
    with closing(base.db()) as c,c:
        c.executescript("""
        begin immediate;
        create table if not exists wf_task(id integer primary key,creator integer not null,starts text not null,reported text,report_note text,client integer,source text,created text not null);
        create table if not exists wf_client(id integer primary key,email text not null,phone text not null,last_contact text not null,rev integer not null default 1);
        create table if not exists wf_call(id integer primary key,client integer not null,owner integer not null,due text not null,created text not null,closed text,outcome text);
        create unique index if not exists wf_open_call on wf_call(client,owner) where closed is null;
        create table if not exists wf_event(id integer primary key,client integer not null,actor integer,stamp text not null,msg text not null);
        create table if not exists wf_offer(id integer primary key,client integer not null,actor integer not null,sent_on text not null,name text not null,size integer not null,content blob not null);
        create index if not exists wf_offer_client on wf_offer(client,id);
        create table if not exists wf_sso_used(id text primary key,expires integer not null);
        create table if not exists wf_request(actor integer,nonce text,destination text not null,primary key(actor,nonce));
        insert or ignore into wf_task(id,creator,starts,source,created)
        select id,coalesce((select min(id) from users where admin=1),uid),'0001-01-01','','' from tasks;
        insert or ignore into wf_client(id,email,phone,last_contact)
        select id,case when contact like '%@%' then contact else '' end,case when contact not like '%@%' then coalesce(contact,'') else '' end,'' from clients;
        """)
        # Migrate each legacy follow-up only once, including across simultaneous restarts.
        c.execute("""insert into wf_call(client,owner,due,created)
        select id,uid,follow,'' from clients c where coalesce(follow,'')<>'' and status not in ('Oferta przyjęta','Oferta odrzucona')
        and not exists(select 1 from wf_call b where b.client=c.id)""")


def callback(c,cid,uid,due):
    if not due:return
    current=c.execute('select * from wf_call where client=? and owner=? and closed is null',(cid,uid)).fetchone()
    if current and current['due']==due:return
    if current:raise ValueError('Najpierw rozlicz poprzednie oddzwonienie, aby wyznaczyć następne.')
    c.execute('insert into wf_call(client,owner,due,created) values(?,?,?,?)',(cid,uid,dt(due),stamp()))
def customer_fields(p):
    name,email,phone=(field(p,'name',220),field(p,'email',254),field(p,'phone',120))
    if email and not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',email):
        raise ValueError('Popraw e-mail klienta lub pozostaw pole puste.')
    on=dt(field(p,'contact_on'),False)
    if on and on>today():raise ValueError('Data odbytego kontaktu nie może przypadać w przyszłości.')
    return name,email,phone,on
def new_customer(c,u,p,owner):
    name,email,phone,on=customer_fields(p)
    cid=c.execute("""insert into clients(uid,name,contact,notes,status,follow,reason) values(?,?,?,?,?,'','')""",
             (owner,name,email or phone,field(p,'notes'),'Nowy klient')).lastrowid
    c.execute('insert into wf_client(id,email,phone,last_contact) values(?,?,?,?)',(cid,email,phone,on))
    event(c,u,'Utworzono kartę klienta'+(' · kontakt '+on if on else ''),cid)
    return cid
def close_call(c,u,cid,call_id,note,on):
    item=c.execute('select * from wf_call where id=? and client=? and closed is null',(call_id,cid)).fetchone()
    if not item or (item['owner']!=u['id'] and not u['admin']):raise ValueError('Oddzwonienie jest niedostępne lub już rozliczone.')
    on=dt(on)
    if on>today():raise ValueError('Data kontaktu nie może przypadać w przyszłości.')
    c.execute('update wf_call set closed=?,outcome=? where id=?',(stamp(),note,item['id']))
    c.execute('update wf_client set last_contact=max(last_contact,?),rev=rev+1 where id=?',(on,cid))
    event(c,u,'Wykonano oddzwonienie '+on+' · '+note,cid)
def save(c,u,p,file):
    action=p.get('action')
    uid=u['id']
    cid=field(p,'client_id')
    if action=='assign':
        person=need(c.execute('select id,email from users where email=? collate nocase',(field(p,'assignee'),)).fetchone(),'Wybierz e-mail osoby z zespołu.')
        if not u['admin'] and person['id']!=uid:raise ValueError('Możesz przydzielać zadania sobie.')
        start,end=dt(field(p,'start')),dt(field(p,'due'))
        if end<start:raise ValueError('Koniec terminu musi przypadać w dniu rozpoczęcia lub później.')
        title=need(field(p,'title',1200),'Wpisz treść polecenia.')
        if p.get('with_client'):
            if cid:
                client(c,u,cid)
                on=dt(field(p,'contact_on'),False)
                if on:
                    if on>today():raise ValueError('Data kontaktu nie może przypadać w przyszłości.')
                    c.execute('update wf_client set last_contact=max(last_contact,?),rev=rev+1 where id=?',(on,cid))
                    event(c,u,'Zarejestrowano kontakt '+on,cid)
            else:cid=new_customer(c,u,p,person['id'])
            callback(c,cid,uid,field(p,'callback'))
        else:cid=None
        i=c.execute('insert into tasks(uid,title,due) values(?,?,?)',(person['id'],title,end)).lastrowid
        c.execute('insert into wf_task(id,creator,starts,client,source,created) values(?,?,?,?,?,?)',(i,uid,start,cid,field(p,'source',350),stamp()))
        base.queue(c,'new/'+str(i),person['email'],f'Nowe polecenie #{i}: {title}\nOd {start} do {end}.')
        event(c,u,f'Przypisano polecenie #{i} do {person["email"]} · {title}',cid)
        return '/?view=tasks&item='+str(i)
    if action in ('report','approve','return','explain'):
        t=task(c,u,p.get('id'))
        if t['done']:raise ValueError('Polecenie jest już zaakceptowane.')
        note=field(p,'note')
        if action in ('report','explain'):
            if t['uid']!=uid:raise ValueError('Ta czynność należy do wykonawcy.')
            if action=='report':
                if t['reported']:raise ValueError('Zgłoszenie czeka na akceptację.')
                c.execute('update wf_task set reported=?,report_note=? where id=?',(stamp(),note,t['id']))
                base.queue(c,'submitted/'+secrets.token_hex(12),t['issuer'],'Do akceptacji: '+t['title'])
                label='Zgłoszono wykonanie'
            else:
                need(note,'Wpisz powód niewykonania.')
                c.execute('insert or replace into reasons values(?,?,?)',(t['id'],today(),note))
                base.queue(c,'reason/'+secrets.token_hex(12),t['issuer'],'Powód niewykonania: '+t['title']+' — '+note)
                label='Wyjaśnienie'
        else:
            if not t['reported'] or uid!=t['creator']:raise ValueError('Akceptację wykonuje zlecający po zgłoszeniu wykonania.')
            if action=='approve':
                c.execute('update tasks set done=? where id=?',(stamp(),t['id']))
                label='Zaakceptowano wykonanie'
            else:
                need(note,'Podaj, co należy poprawić.')
                c.execute('update wf_task set reported=null,report_note=null where id=?',(t['id'],))
                label='Zwrócono do poprawy'
            base.queue(c,'decision/'+secrets.token_hex(12),t['recipient'],label+': '+t['title']+(' — '+note if note else ''))
        event(c,u,f'{label} · #{t["id"]} {t["title"]}'+(' · '+note if note else ''),t['client'])
        return '/?view=tasks&item='+str(t['id'])
    if action=='create_client':
        cid=new_customer(c,u,p,uid)
        callback(c,cid,uid,field(p,'callback'))
    elif action in ('edit','stage','callback','call_done','offer'):
        r=client(c,u,cid)
        if action in ('edit','stage') and str(r['rev'])!=p.get('rev'):
            raise ValueError('Karta została zmieniona. Odśwież ją przed kolejnym zapisem.')
        if action=='edit':
            name,email,phone,on=customer_fields(p)
            c.execute('update clients set name=?,contact=?,notes=? where id=?',(name,email or phone,field(p,'notes'),cid))
            c.execute('update wf_client set email=?,phone=?,last_contact=?,rev=rev+1 where id=?',(email,phone,on,cid))
            event(c,u,'Zaktualizowano kartę'+(' · kontakt '+on if on and on!=r['last_contact'] else ''),cid)
        elif action=='offer':
            need(file and len(file[1]),'Dołącz plik rzeczywiście wysłanej oferty.')
            when=dt(field(p,'sent_on'))
            if when>today():raise ValueError('Data wysłania oferty nie może przypadać w przyszłości.')
            if r['status'] in CLOSED:raise ValueError('Wznów proces przed dodaniem oferty.')
            name,content=file
            c.execute('insert into wf_offer(client,actor,sent_on,name,size,content) values(?,?,?,?,?,?)',(cid,uid,when,name,len(content),content))
            c.execute("update clients set status='Oferta wysłana',reason='' where id=?",(cid,))
            c.execute('update wf_client set rev=rev+1 where id=?',(cid,))
            event(c,u,'Oferta wysłana '+when+' · '+name,cid)
        elif action=='stage':
            stage=field(p,'stage')
            if stage not in STAGES or stage=='Oferta wysłana':raise ValueError('Wysłaną ofertę zapisz razem z jej plikiem.')
            note=field(p,'note')
            if stage in ('Klient zrezygnował','Kontakt zakończony'):need(note,'Podaj powód zakończenia lub rezygnacji.')
            c.execute('update clients set status=?,reason=? where id=?',(stage,note,cid))
            c.execute('update wf_client set rev=rev+1 where id=?',(cid,))
            if stage in CLOSED:
                c.execute('update wf_call set closed=?,outcome=? where client=? and closed is null',(stamp(),stage+' · '+note,cid))
                c.execute("update clients set follow='' where id=?",(cid,))
            elif field(p,'callback'):
                callback(c,cid,uid,field(p,'callback'))
            event(c,u,'Etap · '+stage+(' · '+note if note else ''),cid)
        elif action=='callback':
            if r['status'] in CLOSED:raise ValueError('Proces jest zakończony. Wybierz etap dalszej obsługi.')
            due=dt(field(p,'callback'))
            callback(c,cid,uid,due)
            event(c,u,'Zaplanowano oddzwonienie na '+due,cid)
        elif action=='call_done':
            note=need(field(p,'note'),'Wpisz wynik rozmowy lub próby kontaktu.')
            close_call(c,u,cid,p.get('call'),note,field(p,'contact_on'))
            callback(c,cid,uid,field(p,'callback'))
    else:raise ValueError('Nieznana czynność.')
    return '/?view=client&client='+str(cid)

def eligible(key,c,at=None):
    """Recheck a delayed reminder at delivery time, including acceptance and callback closure."""
    at=at or base.now()
    parts=key.split('/')
    if parts[0] in ('task','approval','missing','call','client') and len(parts)==3:
        kind,i,d=parts
        if d!=at.date().isoformat():return False
        if kind=='client':return False  # Migrated reminders use callback IDs.
        if kind=='call':
            return bool(c.execute('select 1 from wf_call where id=? and closed is null and due<=?',(i,d)).fetchone())
        t=c.execute(TASKS+' where t.id=?',(i,)).fetchone()
        if not t or t['done'] or t['starts']>d:return False
        if kind=='approval':return bool(t['reported'])
        if kind=='missing':
            return not t['reported'] and not c.execute('select 1 from reasons where task=? and day=?',(i,d)).fetchone()
    return True
def schedule(c):
    at=base.now()
    if at.hour<7:return
    day=at.date().isoformat()
    cutoff=at.replace(hour=7,minute=0,second=0,microsecond=0).isoformat(timespec='seconds')
    for t in c.execute(TASKS+' where t.done is null and x.starts<=?',(day,)):
        if t['created']<=cutoff:
            msg=('Oczekuje na akceptację' if t['reported'] else 'Do wykonania')+f': #{t["id"]} {t["title"]}\nTermin do {t["due"]}.'
            base.queue(c,f'task/{t["id"]}/{day}',t['recipient'],msg)
            if t['reported'] and t['reported']<=cutoff and t['creator']!=t['uid']:
                base.queue(c,f'approval/{t["id"]}/{day}',t['issuer'],'Zaakceptuj wykonanie: '+t['title'])
        if at.hour>=16 and t['due']<=day and not t['reported'] and not c.execute('select 1 from reasons where task=? and day=?',(t['id'],day)).fetchone():
            base.queue(c,f'missing/{t["id"]}/{day}',t['issuer'],'Brak wyjaśnienia do 16:00: '+t['title']+' — '+t['recipient'])
    for b in c.execute("""select b.*,u.email as recipient,c.name,x.phone,x.email from wf_call b join users u on u.id=b.owner
        join clients c on c.id=b.client join wf_client x on x.id=c.id where b.closed is null and b.due<=? and b.created<=?""",(day,cutoff)):
        contact=' · '.join(v for v in [b['name'],b['phone'],b['email']] if v) or 'Klient #'+str(b['client'])
        if not b['created'] and c.execute('select 1 from mail where k=? and sent=1',(f'client/{b["client"]}/{day}',)).fetchone():
            continue
        base.queue(c,f'call/{b["id"]}/{day}',b['recipient'],f'Oddzwoń do klienta: {contact}\nTermin {b["due"]}.\n{base.URL}/?view=client&client={b["client"]}')

def input_(k,label,value='',typ='text',required=False):
    return f'<label>{E(label)}<input name="{E(k)}" type="{E(typ)}" value="{E(value)}"'+(' required' if required else '')+'></label>'
def hidden(k,v):return f'<input type="hidden" name="{E(k)}" value="{E(v)}">'
def select(k,label,rows,current='',blank=False):
    opts=('<option value="">Wybierz…</option>' if blank else '')+''.join(f'<option value="{E(i)}"'+(' selected' if str(i)==str(current) else '')+'>'+E(name)+'</option>' for i,name in rows)
    return f'<label>{E(label)}<select name="{E(k)}">{opts}</select></label>'
def note(k,label,v=''):
    return '<label>'+E(label)+'<textarea name="'+E(k)+'" maxlength="2000">'+E(v)+'</textarea></label>'
def form(u,action,fields,button,upload=False):
    return ('<form action="/workflow/save" method="post"'+(' enctype="multipart/form-data"' if upload else '')+'>'+
        hidden('csrf',u['csrf'])+hidden('action',action)+hidden('nonce',secrets.token_hex(18))+fields+'<button>'+E(button)+'</button></form>')
def display(r):return r['name'] or r['email'] or r['phone'] or 'Klient #'+str(r['id'])
def dates(r=None):
    return input_('contact_on','Data ostatniego kontaktu',r['last_contact'] if r else '', 'date')
def personal(r=None):
    return (input_('name','Klient lub firma',r['name'] if r else '')+input_('email','E-mail klienta',r['email'] if r else '','email')+
            input_('phone','Telefon klienta',r['phone'] if r else '','tel'))
def follow():return input_('callback','Termin mojego oddzwonienia','','date')
def go(cid):return f'<a href="/?view=client&amp;client={int(cid)}">Karta klienta</a>'
def details(title,content):return '<details><summary>'+E(title)+'</summary>'+content+'</details>'
def page(c,u,csrf,q):
    view=q.get('view','tasks')
    if view not in ('tasks','assign','clients','client'):return old_page(c,u,csrf,q)
    # Reuse login, password/recovery, team and audit screens from the installed version.
    links=[('tasks','Polecenia'),('assign','Przypisz polecenie'),('clients','Klienci i oferty'),('history','Dziennik pracy'),('password','Zmień hasło')]
    if u['admin']:links.append(('team','Zespół'))
    out='<header><strong>PROHOUSE</strong><span>'+E(u['name'])+'</span>'+base.form('logout','','Wyloguj',csrf)+'</header><main><nav>'+''.join(f'<a href="/?view={i}">{E(n)}</a>' for i,n in links)+'</nav>'
    if view=='assign':
        team=c.execute('select email,name from users where ? or id=? order by name',(u['admin'],u['id']))
        entries=c.execute(CLIENTS+' where '+ACCESS+' order by c.name,c.id',who(u))
        options='<option value="">Nowa karta klienta</option>'+''.join(f'<option value="{r["id"]}" data-email="{E(r["email"])}">{E(display(r))} · #{r["id"]}</option>' for r in entries)
        cards='<label>Karta klienta<select name="client_id">'+options+'</select></label>'
        fields=select('assignee','Komu przypisujesz polecenie?',[(r['email'],r['name']+' · '+r['email']) for r in team],blank=True)
        fields+=note('title','Co należy wykonać?')+input_('start','Od kiedy',today(),'date',True)+input_('due','Do kiedy',today(),'date',True)
        fields+='<label><input type="checkbox" name="with_client" value="1"> Kontakt z klientem</label><fieldset data-contact hidden><legend>Kontakt z klientem</legend>'+cards+'<div data-new-customer>'+personal()+note('notes','Uwagi')+'</div>'+dates()+follow()+'</fieldset>'
        fields+=hidden('source','')+'<small data-source></small>'
        return out+'<h1>Przypisz polecenie</h1>'+form(u,'assign',fields,'Przypisz polecenie')
    if view=='clients':
        out+='<h1>Klienci i oferty</h1>'+details('Dodaj klienta',form(u,'create_client',personal()+dates()+follow()+note('notes','Uwagi'),'Dodaj klienta'))
        for r in c.execute(CLIENTS+' where '+ACCESS+' order by c.id desc',who(u)):
            out+=f'<article><h2>{E(display(r))}</h2><p>{E(r["status"])} · {E(r["phone"])} {E(r["email"])}</p>{go(r["id"])}</article>'
        return out
    if view=='client':
        r=client(c,u,q.get('client'))
        cid=r['id']
        cidfield=hidden('client_id',cid)
        rev=hidden('rev',r['rev'])
        out+=f'<h1>{E(display(r))}</h1><p>{E(r["status"])} · Ostatni kontakt: {E(r["last_contact"] or "brak wpisu")}</p>'
        if r['reason']:out+='<p>'+E(r['reason'])+'</p>'
        out+=details('Dane i historia kontaktu',form(u,'edit',cidfield+rev+personal(r)+dates(r)+note('notes','Uwagi',r['notes']),'Zapisz dane'))+'<h2>Oddzwonienia</h2>'
        calls=c.execute('select b.*,u.email from wf_call b join users u on u.id=b.owner where client=? and closed is null order by due',(cid,)).fetchall()
        for b in calls:
            out+=f'<article><strong>{E(b["due"])} · {E(b["email"])}</strong>'
            if b['owner']==u['id'] or u['admin']:
                out+=details('Rozlicz oddzwonienie',form(u,'call_done',cidfield+hidden('call',b['id'])+input_('contact_on','Data kontaktu',today(),'date',True)+note('note','Wynik kontaktu')+follow(),'Zapisz wykonanie'))
            out+='</article>'
        if r['status'] not in CLOSED and not any(b['owner']==u['id'] for b in calls):
            out+=form(u,'callback',cidfield+input_('callback','Termin mojego oddzwonienia','','date',True),'Zaplanuj oddzwonienie')
        out+='<h2>Oferty wysłane do klienta</h2>'
        for f in c.execute('select id,name,sent_on,size from wf_offer where client=? order by id desc',(cid,)):
            out+=f'<p>{E(f["sent_on"])} · <a href="/workflow/offer/{f["id"]}">{E(f["name"])}</a></p>'
        if r['status'] not in CLOSED:
            out+=details('Dodaj wysłaną ofertę',form(u,'offer',cidfield+input_('sent_on','Data wysłania',today(),'date',True)+'<label>Plik wysłanej oferty<input type="file" name="offer_file" required></label>','Zapisz ofertę',True))
        out+=details('Dalszy etap lub zakończenie',form(u,'stage',cidfield+rev+select('stage','Etap',[(s,s) for s in STAGES if s!='Oferta wysłana'],r['status'],True)+note('note','Dalsze kroki lub powód zakończenia')+input_('callback','Data następnego oddzwonienia','','date'),'Zapisz etap'))
        out+='<h2>Historia klienta</h2>'
        for row in c.execute('select e.*,u.name from wf_event e left join users u on u.id=e.actor where client=? order by e.id desc',(cid,)):
            out+='<p><small>'+E(row['stamp'][:16].replace('T',' ')+' · '+(row['name'] or ''))+'</small><br>'+E(row['msg'])+'</p>'
        return out
    out+='<h1>Polecenia</h1><p><a href="/?view=assign">Przypisz polecenie</a></p>'
    rows=c.execute(TASKS+' where (? or t.uid=? or x.creator=?) order by t.done is not null,t.due,t.id desc',(u['admin'],u['id'],u['id'])).fetchall()
    for t in rows:
        i=t['id']
        status=('Zaakceptowane' if t['done'] else 'Do akceptacji' if t['reported'] else 'Po terminie' if t['due']<today() else 'Do wykonania')
        start=t['starts'] if t['starts']!='0001-01-01' else 'brak daty historycznej'
        out+=f'<article id="task-{i}"><small>#{i} · {E(status)}</small><h2>{E(t["title"])}</h2><p>{E(t["recipient"])} · od {E(start)} do {E(t["due"])}</p><p>Zleca {E(t["issuer"])}</p>'
        if t['source']:out+='<p>Z wiadomości: '+E(t['source'])+'</p>'
        if t['client']:out+=go(t['client'])
        if t['reported']:out+='<p>Zgłoszono '+E(t['reported'][:16].replace('T',' '))+' · '+E(t['report_note'])+'</p>'
        if t['done']:out+='<p>Akceptacja · '+E(t['done'][:16].replace('T',' '))+'</p>'
        if not t['done'] and not t['reported'] and t['uid']==u['id']:
            out+=form(u,'report',hidden('id',i)+note('note','Informacja o wykonaniu'),'Zgłoś wykonanie do akceptacji')
            out+=details('Wyjaśnij opóźnienie',form(u,'explain',hidden('id',i)+note('note','Powód niewykonania'),'Przekaż wyjaśnienie'))
        if not t['done'] and t['reported'] and t['creator']==u['id']:
            out+=form(u,'approve',hidden('id',i),'Akceptuję wykonanie')+details('Zwróć do poprawy',form(u,'return',hidden('id',i)+note('note','Co trzeba poprawić?'),'Zwróć do poprawy'))
        reason=c.execute('select day,reason from reasons where task=? order by day desc limit 1',(i,)).fetchone()
        if reason:out+='<p>Wyjaśnienie '+E(reason['day'])+' · '+E(reason['reason'])+'</p>'
        out+='</article>'
    return out if rows else out+'<p>Brak przydzielonych poleceń.</p>'

def request_data(env):
    kind=env.get('CONTENT_TYPE','application/x-www-form-urlencoded')
    multipart=kind.split(';')[0].strip().lower()=='multipart/form-data'
    size=int(env.get('CONTENT_LENGTH') or 0)
    if size<=0 or size>(MAX_FILE+65536 if multipart else 32768):raise ValueError('Formularz jest pusty lub za duży. Limit pliku oferty wynosi 32 MB.')
    raw=env['wsgi.input'].read(size)
    if not multipart:
        if kind.split(';')[0].strip().lower()!='application/x-www-form-urlencoded':raise ValueError('Nieobsługiwany formularz.')
        return {k:v[0] for k,v in parse_qs(raw.decode(),keep_blank_values=True,max_num_fields=40).items()},None
    if '\r' in kind or '\n' in kind:raise ValueError('Nieprawidłowy formularz.')
    message=BytesParser(policy=policy.default).parsebytes(b'Content-Type: '+kind.encode('ascii')+b'\r\nMIME-Version: 1.0\r\n\r\n'+raw)
    if not message.is_multipart() or message.defects:raise ValueError('Nie udało się odczytać załącznika.')
    p,file={},None
    for part in message.iter_parts():
        k=part.get_param('name',header='content-disposition')
        if not k or part.is_multipart() or k in p or len(p)>40:raise ValueError('Nieprawidłowe pola formularza.')
        payload=part.get_payload(decode=True) or b''
        if k=='offer_file':
            if file or len(payload)>MAX_FILE:raise ValueError('Dodaj jeden plik do 32 MB.')
            name=(part.get_filename() or '').replace('\\','/').rsplit('/',1)[-1]
            name=re.sub(r'[\x00-\x1f\x7f]','_',name).strip()[:240]
            if name and payload:file=(name,payload)
        else:
            if len(payload)>9000:raise ValueError('Za długie pole.')
            p[k]=payload.decode('utf-8')
    return p,file

def route(c,u,env,start,headers):
    path=env.get('PATH_INFO','/')
    method=env['REQUEST_METHOD']
    def response(status,body=b'',extra=()):
        start(status,[*headers,*extra])
        return [body]
    if path=='/workflow/form.js' and method=='GET':
        return response('200 OK',Path(__file__).with_name('crm-form.js').read_bytes(),[('Content-Type','application/javascript; charset=utf-8')])
    if path=='/workflow/from-mail' or path.startswith('/workflow/sso/'):
        return crm_sso.handle(base,c,env,start,headers)
    if not u:return response('401 Unauthorized','Zaloguj się do panelu poleceń.'.encode(),[('Content-Type','text/plain; charset=utf-8')])
    offer=re.fullmatch(r'/workflow/offer/(\d+)',path)
    if offer and method=='GET':
        f=c.execute('select client,name,size from wf_offer where id=?',(offer[1],)).fetchone()
        if not f or not c.execute(CLIENTS+' where c.id=? and '+ACCESS,(f['client'],*who(u))).fetchone():
            return response('404 Not Found')
        body=c.execute('select content from wf_offer where id=?',(offer[1],)).fetchone()[0]
        return response('200 OK',body,[('Content-Type','application/octet-stream'),('Content-Disposition',"attachment; filename*=UTF-8''"+quote(f['name'],safe='')),('X-Content-Type-Options','nosniff'),('Content-Length',str(len(body)))])
    if path!='/workflow/save' or method!='POST':return response('404 Not Found')
    if env.get('HTTP_ORIGIN',base.URL)!=base.URL:return response('403 Forbidden')
    p,file=request_data(env)
    if not hmac.compare_digest(str(p.get('csrf','')).encode(),u['csrf'].encode()):return response('403 Forbidden')
    nonce=field(p,'nonce')
    if not re.fullmatch('[a-f0-9]{36}',nonce):raise ValueError('Odśwież formularz i spróbuj ponownie.')
    with c:
        c.execute('begin immediate')
        old=c.execute('select destination from wf_request where actor=? and nonce=?',(u['id'],nonce)).fetchone()
        if old:destination=old[0]
        else:
            destination=save(c,u,p,file)
            c.execute('insert into wf_request values(?,?,?)',(u['id'],nonce,destination))
    return response('303 See Other',extra=[('Location',destination)])
def compatible(c,u,action,p):
    if action=='task':
        row=c.execute('select email from users where id=?',(p.get('uid'),)).fetchone()
        save(c,u,{**p,'action':'assign','assignee':row[0] if row else '', 'start':today()},None)
    elif action in ('done','reason'):
        save(c,u,{**p,'action':'report' if action=='done' else 'explain','note':p.get('reason','')},None)
    elif action=='client':
        raise ValueError('Otwórz aktualną kartę w zakładce Klienci i oferty. Każdą wysłaną ofertę zapisz z plikiem.')
    else:old_act(c,u,action,p)
def bind(module):
    global base,legacy_init,old_page,old_act
    base=module
    base.CSS+='\n'+Path(__file__).with_name('crm-style.css').read_text()
    legacy_init,old_page,old_act=base.init,base.dashboard,base.act
    base.init,base.dashboard,base.act,base.schedule=init,page,compatible,schedule
