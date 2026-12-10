"""Reevaluate stored OCR privately on the host. Updates are limited to the OCR column."""
import argparse
import json
import subprocess
from pathlib import Path

def sql(query):
    return subprocess.check_output(['docker','exec','-i','supabase-db','psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres'],input=query,text=True).strip()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    base=Path(__file__).resolve().parents[1]
    command=['docker','ps','--filter','publish=3302','--format','{{.Image}}']
    image=subprocess.check_output(command,text=True).strip()
    if not image or '\n' in image:raise ValueError('Nie rozpoznano instancji portalu')
    raw=sql("""select json_build_object('id',id,'category',category,'signature',md5(purchase_scan::text),'scan',purchase_scan)
      from public.documents where category in ('faktury','platnosci') and deleted_at is null and purchase_scan is not null""")
    if not raw:print('Brak odczytów.');return
    runner="""import {createInterface} from 'node:readline';import {finishScan} from '/ocr/purchase-text.mjs';
    for await(const line of createInterface({input:process.stdin})){
      const row=JSON.parse(line),original=row.scan;
      const result=finishScan([{text:original.text,digital:false}],row.category).scan;
      const fields=['invoice_number','invoice_date','gross_amount','supplier'];
      const prior=original.values;
      for(const field of fields){if(result.values[field]==null&&prior[field]!=null)result.values[field]=prior[field];}
      const count=v=>fields.filter(k=>v[k]!=null).length;
      const warnings=[...new Set([...original.warnings.filter(w=>!w.startsWith('Do sprawdzenia:')), ...result.warnings.filter(w=>!w.startsWith('Do sprawdzenia:'))])];
      const missing=fields.filter(k=>result.values[k]==null).map(k=>({invoice_number:'numer',invoice_date:'data',gross_amount:'kwota brutto',supplier:'sprzedawca'})[k]);
      if(missing.length)warnings.push('Do sprawdzenia: '+missing.join(', ')+'.');
      const scan={...original,values:{...result.values,auto_book:false},details:result.details,warnings,version:2};
      console.log(JSON.stringify({id:row.id,signature:row.signature,category:row.category,scan,before:count(prior),after:count(scan.values)}));
    }"""
    proc=subprocess.run(['docker','run','--rm','-i','--network','none','--read-only','--cap-drop','ALL','--user','0:0','--security-opt','no-new-privileges',
      '-v',str(base/'lib')+':/ocr:ro','--entrypoint','node',image,'--input-type=module','-e',runner],input=raw+'\n',text=True,capture_output=True)
    if proc.returncode:
        errors=[l[:200] for l in proc.stderr.splitlines() if any(k in l for k in ('Error:', 'code:', 'denied', 'ERR_', 'Cannot find', 'standard input')) and len(l)<500]
        raise SystemExit('Nie udało się przeliczyć indeksu. '+ ' '.join(errors[:4]))
    records=[json.loads(line) for line in proc.stdout.splitlines() if line]
    print('Dokumenty:',len(records),'Komplet przed:',sum(r['before']==4 for r in records),'Komplet po:',sum(r['after']==4 for r in records))
    if args.apply:
        # COPY to a temporary table. Data never become SQL or shell commands.
        lines=['begin;','create temporary table ocr_review (payload jsonb) on commit drop;',r'\copy ocr_review(payload) from stdin']
        for r in records:lines.append(json.dumps(r,ensure_ascii=True).replace('\\','\\\\'))
        lines += [r'\.','''with written as (update public.documents d set purchase_scan=r.payload->'scan' from ocr_review r
          where d.id=(r.payload->>'id')::uuid and d.deleted_at is null and d.category=r.payload->>'category'
          and md5(d.purchase_scan::text)=r.payload->>'signature' returning d.id) select count(*) from written;''','commit;']
        print('Zaktualizowano odczyty:',sql('\n'.join(lines)))
if __name__=='__main__':main()
