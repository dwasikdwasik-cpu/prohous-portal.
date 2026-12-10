import {moneyValues} from './invoice-validation.mjs';
import {reconcileInvoiceReadings} from './invoice-readings.mjs';

export const fold = value => String(value ?? '').toLowerCase().replace(/ł/g, 'l')
  .normalize('NFD').replace(/\p{M}/gu, '');
const datePattern = /\b(?:20\d\d[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]20\d\d)\b/;
const amountPattern = /(?<![\d.,-])(?:\d{1,3}(?:[ .]\d{3})+|\d+)[,.]\d{2}(?![\d.,])/g;
const single = values => { const matches = [...new Set(values.filter(Boolean))]; return matches.length === 1 ? matches[0] : null; };
function iso(raw) {
  if (!raw) return null;
  let parts = raw.split(/[-./]/);
  if (parts[0].length !== 4) parts = parts.reverse();
  const value = parts.map(p => p.padStart(2, '0')).join('-');
  const date = new Date(value + 'T00:00:00Z');
  return Number.isFinite(+date) && date.toISOString().slice(0, 10) === value ? value : null;
}
function cells(line) {
  return [...line.matchAll(/\S(?:.*?\S)?(?=\s{2,}|$)/g)].map(m => ({at:m.index, value:m[0]}));
}
function below(lines, index, col) {
  for (const line of lines.slice(index + 1, index + 4)) {
    const row = cells(line);
    if (!row.length) continue;
    if (row.length === 1 && col === 0) return row[0].value;
    const nearest = row.slice().sort((a,b) => Math.abs(a.at-col)-Math.abs(b.at-col))[0];
    return nearest && Math.abs(nearest.at-col) < 24 ? nearest.value : '';
  }
  return '';
}
function getParty(lines, heading, receipt = false) {
  const idx = lines.findIndex(line => cells(line).some(c => heading.test(fold(c.value))));
  const header = idx < 0 ? null : cells(lines[idx]).find(c => heading.test(fold(c.value)));
  // Some fiscal exports flatten both columns into one line: pair the two
  // explicit names and tax IDs in the order of the party headings.
  const paired=lines.findIndex(line=>/sprzedawca.*nabywca|nabywca.*sprzedawca/.test(fold(line)));
  if(paired>=0){
    const labels=fold(lines[paired]).match(/sprzedawca|nabywca/g)||[];
    const ordinal=labels.findIndex(l=>heading.test(l));
    const section=lines.slice(paired+1,paired+15);
    const names=section.map(l=>[...l.matchAll(/\bNazwa\s*:\s*(.*?)(?=\s+Nazwa\s*:|$)/gi)].map(m=>m[1].trim())).find(a=>a.length===2);
    const ids=section.map(l=>[...l.matchAll(/\bNIP\s*:\s*(?:PL\s*)?((?:\d[ -]*){9}\d)/gi)].map(m=>m[1].replace(/\D/g,''))).find(a=>a.length===2);
    if(ordinal>=0 && names?.[ordinal])return {name:names[ordinal],nip:ids?.[ordinal]||null,block:[names[ordinal],ids?.[ordinal]].filter(Boolean).join('\n')};
  }
  if (!header && !receipt) return {};
  const siblings = header ? cells(lines[idx]).filter(c => /^(?:sprzedawca|wystawca|nabywca|odbiorca)\b/.test(fold(c.value))) : [];
  // Recreate columns by order, also for OCR rows whose horizontal positions vary.
  const slot = Math.max(0, siblings.findIndex(c => c.at === header?.at));
  const block = [], inline = header?.value.replace(/^(?:sprzedawca|wystawca|nabywca|odbiorca)\s*[:：]?\s*/i,'');
  if (inline) block.push(inline);
  for (const line of lines.slice(idx+1, idx+15)) {
    const parts = cells(line);
    if (!parts.length) continue;
    if (/^\s*(?:lp[. ]|cena\s{2,}|nazwa towaru|numer rejestrowy|bank:)/i.test(fold(line))) break;
    const part = parts[siblings.length > 1 ? slot : 0];
    if (header && siblings.length <= 1 && part && part.at > header.at+35) continue;
    if (!part || (siblings.length > 1 && parts.length === 1 && slot === 0 && part.at > (siblings[0].at+siblings[1].at)/2)) continue;
    if (/^(?:nabywca|odbiorca|sprzedawca|bank\b|nr rachunku|numer rejestrowy|paragon|faktura|sposob platnosci|lp\b|nazwa towaru|data wystawienia|podpis|opis\b)/.test(fold(part.value))) break;
    block.push(part.value);
  }
  const nip = block.join('\n').match(/\bNIP\s*:?\s*(?:PL\s*)?((?:\d[ _-]*){9}\d)(?![ _-]*\d)/i)?.[1]?.replace(/\D/g,'');
  const nameParts = [];
  for (const s of block) {
    if (/^(?:nip\b|pl\s*\d|\d|ul\.|al\.|tel\.|www\.|e-mail)|,\s*(?:ul\.|al\.)/i.test(s)) break;
    if (nameParts.length && !/^(?:odpowiedzialno[sś]ci[aą]|z ograniczon[aą]|sp[óo][łl]ka|sp\.|s\.a\.)(?:\s|$)/i.test(s)) break;
    if (/\p{L}{2}/u.test(s)) nameParts.push(s.replace(/^Nazwa\s*:\s*/i,''));
  }
  return {name:nameParts.join(' ').replace(/\bSP\. Z O\.O[0O]\./gi,'SP. Z O.O.') || null, nip:nip || null, block:block.join('\n')};
}
function polishAccount(text) {
  const match=text.match(/(?:rachunk(?:u|ek)|numer konta|nr konta)\s*[:.]?\s*(?:PL\s*)?((?:\d[ -]*){25}\d)\b/i);
  if(!match)return null;
  const digits=match[1].replace(/\D/g,'');
  const rearranged=digits.slice(2)+'2521'+digits.slice(0,2);
  let remainder=0;for(const digit of rearranged)remainder=(remainder*10+Number(digit))%97;
  return remainder===1?digits:null;
}
function headerCompany(lines) {
  const ownerEnd=lines.findIndex(l=>/\b(?:nabywca|odbiorca)\b/.test(fold(l)));
  const top=lines.slice(0,ownerEnd>=0?Math.min(ownerEnd,15):8);
  const marker=top.join('\n').match(/\bNIP[^\p{L}\d\n]{0,5}(?:PL[ .:]*)?((?:\d[ _-]*){9}\d)(?!\d)/iu);
  if(!marker)return null;
  const nip=marker[1].replace(/\D/g,'');
  if([6,5,7,2,3,4,5,6,7].reduce((sum,w,i)=>sum+w*Number(nip[i]),0)%11!==Number(nip[9]))return null;
  const names=top.flatMap(cells).map(c=>c.value.match(/^([\p{L}][\p{L} .,’&-]{2,100}?\bSP\.?\s*Z\s*[O0]\.?\s*[O0]{1,2}\.)/iu)?.[1]).filter(Boolean);
  const name=single(names)?.replace(/^BRZEDSIĘBIORSTWO/i,'PRZEDSIĘBIORSTWO').replace(/SP\.?\s*Z\s*[O0]\.?\s*[O0]{1,2}\.$/iu,'SP. Z O.O.');
  return {name:name||null,nip,block:top.slice(0,6).join('\n')};
}
export function purchaseDetails(text) {
  const lines = String(text).replace(/\r/g,'').split('\n').filter(l=>l.trim());
  const plain = fold(text);
  const receipt = /\bparagon\s+fiskalny\b/i.test(plain);
  const numbers=[], issue=[], sale=[], due=[], gross=[], net=[], vat=[];
  const fiscalRefs=[],printed=[],transactions=[];
  const isPayment=!receipt&&!/faktura|numer faktury/.test(plain)&&/nr transakcji|terminal|autoryzacj/.test(plain);
  let seller = getParty(lines,/^(?:sprzedawca|wystawca)\b/,receipt);
  if(!seller.name && !receipt){const company=headerCompany(lines);if(company)seller=company;}
  const buyer = getParty(lines,/^nabywca\b/);
  const buyerNip = text.match(/NIP\s+nabywcy\s*:?\s*(?:PL\s*)?((?:\d[ -]*){9}\d)/i);
  if (!buyer.nip && buyerNip) buyer.nip=buyerNip[1].replace(/\D/g,'');
  const ksef = text.match(/\b\d{10}-\d{8}-[A-F\d]{12}-[A-F\d]{2}\b/i)?.[0];
  const goods = [],rates=new Set(),payments=new Set(),summaries=new Map();
  let inItems = false;
  for (const [i,line] of lines.entries()) {
    const normalized = fold(line);
    const clean=normalized.replace(/[|¦]/g,' ').replace(/\s+/g,' ').trim();
    const txn=clean.match(/(?:nr|numer) transakcji\s*[:.#-]?\s*((?:\d[ -]?){3,24}\d)/);
    if(txn)transactions.push(txn[1].trim());
    const print=clean.match(/\b(?:nr\s*)?wydr(?:uku|uk)?[.: ]+([0-9]+(?:\s*\/\s*[0-9]+)*)/);
    if(print)printed.push(print[1].replace(/\s/g,''));
    if(receipt){
      const simple=clean.match(/\b(?:[nk]r|numer) faktury uproszczonej\s*[:—-]?\s*([a-z0-9]+(?:\s*\/\s*[a-z0-9]+)+)/);
      if(simple)numbers.push(simple[1].replace(/\s/g,'').toUpperCase());
      if(!/karta|platno|kwota|transakcji|nip|numer ksef|towar/.test(clean)){
        const ref=clean.match(/^(?:[|#.,; ]*)(\d{4,8}\s*\/\s*\d{3,5})(?=\s|$)/);
        if(ref)fiscalRefs.push(ref[1].replace(/\s/g,''));
      }
    }
    const headerNumber=clean.match(/^(?:[|: ]*)?((?:fv|fa|fs|fp|pf|fpf|fvs)(?:[ ./_-]+)[a-z0-9./_-]*\d[a-z0-9./_-]*)$/i);
    if(headerNumber)numbers.push(headerNumber[1].toUpperCase());
    const issueInline=clean.match(/\b(?:wystawiono|data wystawienia(?:, z zastrzezeniem[^:]{1,110})?)\s*:?\s*(\d{1,4}[-./]\d{1,2}[-./]\d{2,4})/);
    if(issueInline)issue.push(iso(issueInline[1]));
    if(/data i miejsce wystawienia/.test(plain)){
      const city=clean.match(/^[^a-z0-9]*(20\d{2}[-./]\d{2}[-./]\d{2})\s+([a-z -]{2,40})\s+(20\d{2}[-./]\d{2}[-./]\d{2})$/);
      if(city)issue.push(iso(city[1]));
    }
    if(isPayment||receipt){
      const timed=clean.match(/(?:^|\s)(20\d{2}[-./]\d{2}[-./]\d{2}|\d{2}[-./]\d{2}[-./]20\d{2})\s+\d{2}:\d{2}(?:\s|$)/);
      if(timed)issue.push(iso(timed[1]));
    }
    const totalLabel=clean.match(/^(?:suma (?:pln|zl)|do zaplaty(?: pln| zl)?)(?:\s|:|$)(.*)$/);
    if(totalLabel){
      const tail=totalLabel[1].trim() || (lines[i+1]||'').trim();
      const cleaned=tail.replace(/(\d)\s*,\s*(\d{2})(?!\d)/g,'$1,$2');
      const amounts=moneyValues(cleaned);if(amounts.length===1&&!/[-−]\s*\d/.test(cleaned))gross.push(amounts[0]/100);
    }
    for(const match of normalized.matchAll(/\b(\d{1,2}(?:[.,]\d{1,2})?)\s*%/g))rates.add(match[1]+'%');
    const payment=normalized.match(/(?:^|\b(?:forma|sposob) platnosci\s*:\s*)(przelew|karta|gotowka|blik)\b/);
    if(payment)payments.add(({gotowka:'gotówka',karta:'karta',przelew:'przelew',blik:'BLIK'})[payment[1]]);
    if(receipt && /^\s*(?:suma|razem)\s*(?:pln|zl)?\s*[:=]?\s*-?\d/i.test(normalized)){
      const amts=moneyValues(normalized);
      if(amts.length===1 && !/[-−]\s*\d/.test(normalized))gross.push(amts[0]/100);
    }
    if (/towar.{0,12}uslug|nazwa (?:towaru|produktu|artykulu)|^\s*pozycje (?:faktury|dokumentu)|paragon fiskalny/.test(normalized)) inItems=true;
    else if (/\b(?:razem|suma|sprzedaz opodatk|podsumowanie|forma platnosci|termin platnosci)\b/.test(normalized)) inItems=false;
    else if ((inItems || (/^\s*\d{1,4}[.)]?\s+\p{L}/u.test(line) && moneyValues(line).length>0)) && line.trim()) goods.push(line.trim());
    const rowAmounts=moneyValues(normalized);
    if(rowAmounts.length===3 && !/[−-]\s*\d+[,.]\d{2}/.test(normalized) && Math.abs(rowAmounts[0]+rowAmounts[1]-rowAmounts[2])<=1 && rowAmounts[2]>0){
      const key=rowAmounts.join('/'),prior=summaries.get(key)||{values:rowAmounts,count:0,context:false};
      prior.count++;prior.context ||= /przelew|platnosc|razem|w\s*tym|podsum/.test(normalized);summaries.set(key,prior);
    }
    const total = normalized.match(/\brazem\s*:?\s+(.*)/);
    if (total) {
      const values=moneyValues(total[1]);
      if (values.length===3 && !/[-−]\s*\d/.test(total[1]) && Math.abs(values[0]+values[1]-values[2])<=1) {
        net.push(values[0]/100);vat.push(values[1]/100);gross.push(values[2]/100);
      }
    }
    for (const cell of cells(line)) {
      const c=fold(cell.value), next=below(lines,i,cell.at);
      const right=cells(line).find(other=>other.at>cell.at)?.value || '';
      const label = c.match(/^(data wystawienia|wystawiono|data sprzedazy|data dostawy|termin platnosci|termin$)\b/);
      if (label) (label[1].startsWith('termin')?due:label[1].startsWith('data s')||label[1].startsWith('data d')?sale:issue).push(iso((c.match(datePattern)||(/^\s*\d/.test(right)?right.match(datePattern):null)||next.match(datePattern))?.[0]));
      if (receipt && /^(?:\d{1,4}[-./]|data\s*[: ])/i.test(c)) issue.push(iso(c.match(datePattern)?.[0]));
      if (/^(?:numer\s*:|nr\s+|(?:nr|numer) paragonu\b|paragon (?:nr|numer)\b|faktura(?: vat| pro forma| proforma)?\s+(?:nr\b|numer\b)|(?:numer|nr) faktury\b)/.test(c)) {
        const raw=cell.value.replace(/^(?:(?:numer|nr)\s+(?:paragonu|faktury)(?: uproszczonej)?|(?:faktura(?: vat| pro forma| proforma)?|paragon)\s+(?:nr|numer)|nr\b|numer\s*:)[.:#\s]*/i,'').trim() || next.trim();
        if (/^[A-Z\d][A-Z\d./_-]{1,79}$/i.test(raw) && /\d/.test(raw) && raw!==ksef && (!/^nr\s+/i.test(cell.value)||/^nr\s+(?:paragonu|faktury)/i.test(cell.value)||/[./-]/.test(raw))) numbers.push(raw);
      }
      for (const [re,arr] of [[/^(?:razem netto|suma netto|wartosc netto|kwota netto)\b/,net],[/^(?:razem vat|suma vat|kwota vat|kwota podatku)\b/,vat],[/^(?:razem do zaplaty|suma (?:pln|zl)|razem brutto|suma brutto|kwota naleznosci ogolem|do zaplaty)\b/,gross]]) {
        if (!re.test(c)) continue;
        const remainder=c.replace(re,'').replace(/^[:\s]+/,'');
        const candidate=remainder || next;
        const amounts=candidate.match(amountPattern)||[];
        if (amounts.length===1 && !/[-−]\s*\d/.test(candidate)) arr.push(moneyValues(amounts[0])[0]/100);
      }
    }
  }
  const confirmed=[...summaries.values()].filter(r=>r.count>=2&&r.context);
  if(confirmed.length===1){const [n,v,g]=confirmed[0].values;net.push(n/100);vat.push(v/100);gross.push(g/100);}
  const uniqMoney = arr => {const a=[...new Set(arr.filter(Number.isFinite))];return a.length===1?a[0]:null};
  return {kind:receipt?'Paragon':/pro[ -]?forma|\bfpf[./-]/.test(plain)?'Proforma':/koryguj|faktura korekta/.test(plain)?'Korekta':isPayment?'Potwierdzenie płatności':'Faktura',
    number:single(numbers)||(!numbers.length && receipt?(single(fiscalRefs)||single(printed)):null)||(!numbers.length&&isPayment?single(transactions):null),printed:single(printed),transaction:single(transactions),issue:single(issue),sale:single(sale),due:single(due),seller,buyer,ksef:ksef||null,
    gross:uniqMoney(gross),net:uniqMoney(net),vat:uniqMoney(vat),rates:[...rates],payment:[...payments],items:goods,
    account:polishAccount(text)};
}
export function finishScan(pages,category='faktury') {
  const full=pages.map(p=>p.text).join('\n\n');
  const alternatives=[{text:full,source:pages.every(p=>p.digital)?'pdf':'ocr',confidence:pages.every(p=>p.digital)?100:80}];
  const parsed=reconcileInvoiceReadings(alternatives,category),details=purchaseDetails(full);
  const fields={invoice_number:details.number,invoice_date:details.issue,gross_amount:details.gross};
  for (const [k,v] of Object.entries(fields)) {
    if(v==null) continue;
    if(k==='invoice_number' && datePattern.test(String(parsed[k])) && parsed[k]!==v && details.number) {parsed[k]=v;parsed.auto_book=false;}
    else if(parsed[k]!=null && parsed[k]!==v) {parsed[k]=null;parsed.auto_book=false;parsed.accounting_note+=' Rozbieżne dane w polu '+k+'.';}
    else if(parsed[k]==null){parsed[k]=v;parsed.auto_book=false;}
  }
  if(details.seller.name) parsed.supplier=details.seller.name;
  if(['Paragon','Proforma','Potwierdzenie płatności'].includes(details.kind)||pages.some(p=>p.warning)) parsed.auto_book=false;
  const scan={version:3,text:full,details,pages:pages.length,warnings:pages.flatMap((p,i)=>p.warning?['Strona '+(i+1)+': '+p.warning]:[]),values:{...parsed}};
  if(pages.some(p=>p.extra?.trim())){
    const secondary=finishScan(pages.map(p=>({text:p.extra||p.text,digital:false})),category);
    for(const key of ['invoice_number','invoice_date','gross_amount','supplier','currency']){
      if((parsed[key]==null||parsed[key]==='UNKNOWN') && secondary.parsed[key]!=null && secondary.parsed[key]!=='UNKNOWN'){
        parsed[key]=secondary.parsed[key];parsed.auto_book=false;
      }
    }
    for(const name of ['seller','buyer']){
      const current=details[name],other=secondary.scan.details[name];
      if(!current.name&&other.name)current.name=other.name;
      if(!current.nip&&other.nip&&(!current.name||!other.name||fold(current.name)===fold(other.name)))current.nip=other.nip;
    }
    scan.values={...parsed};
  }
  const missing=[['invoice_number','numer'],['invoice_date','data'],['gross_amount','kwota brutto'],['supplier','sprzedawca']].filter(([key])=>parsed[key]==null).map(([,label])=>label);
  if(missing.length)scan.warnings.push('Do sprawdzenia: '+missing.join(', ')+'.');
  return {parsed,scan};
}
export function matchesPurchase(doc,query,financial=true) {
  const tokens=fold(query).trim().split(/\s+/).filter(Boolean);
  if(!tokens.length) return true;
  const scan=financial?doc.purchase_scan:null;
  const text=fold([doc.title,...(financial?[doc.invoice_number,doc.supplier,doc.invoice_date,doc.gross_amount,String(doc.gross_amount??'').replace('.',','),scan?.text,scan?.warnings?.length?'Odczyt do sprawdzenia':'',scan?.additional?.map(a=>a.text).join(' '),JSON.stringify(scan?.details||{})]:[])].join(' '));
  const compact=text.replace(/[^\p{L}\p{N}]/gu,'');
  return tokens.every(word=>text.includes(word)||(/\d/.test(word)&&compact.includes(word.replace(/[^\p{L}\p{N}]/gu,''))));
}
