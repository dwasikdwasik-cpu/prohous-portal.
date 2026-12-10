"""Private on-server layout audit. Print masked OCR patterns, never change documents."""
import argparse
import collections
import json
import re
import subprocess
import unicodedata

def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text.lower().replace('ł','l')) if not unicodedata.combining(c))

def mask(line):
    return re.sub(r'\d','9',re.sub(r'\s+',' ',line)).strip()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('field',nargs='?',choices=['invoice_number','gross_amount','invoice_date','supplier','compare','missing'],default='compare')
    options=parser.parse_args()
    query="""select json_build_object('scan',purchase_scan,'original',json_build_object(
      'invoice_number',invoice_number,'gross_amount',gross_amount,'invoice_date',invoice_date,'supplier',supplier),'status',accounting_status,'title',title)
      from public.documents where category in ('faktury','platnosci') and deleted_at is null and purchase_scan is not null order by id"""
    raw=subprocess.check_output(['docker','exec','supabase-db','psql','-X','-qAt','-U','postgres','-d','postgres','-c',query],text=True)
    records=[json.loads(line) for line in raw.splitlines() if line]
    keys=['invoice_number','gross_amount','invoice_date','supplier']
    if options.field=='missing':
        for row in records:
            scan=row['scan'];missing=[k for k in keys if scan['values'].get(k) is None]
            if missing:print(row['title'][:45],scan['details']['kind'],','.join(missing),sep=' | ')
        return
    if options.field=='compare':
        print('typ | pola brakujace | liczba')
        patterns=collections.Counter()
        for row in records:
            scan=row['scan'];v=scan['values'];patterns[scan['details']['kind'],','.join(k for k in keys if not v.get(k)) or 'komplet']+=1
        for (kind,missing),n in sorted(patterns.items()):print(kind,missing,n,sep=' | ')
        return
    patterns=collections.Counter()
    label={'invoice_number':r'faktur|paragon|numer|^nr |^\s*\d{4,}[/#]|^\s*(fv|fa|fs|pf)/',
           'invoice_date':r'data|wystawion|\d{2}[-./]\d{2}[-./]\d{2,4}|\d{4}[-./]\d{2}[-./]\d{2}',
           'gross_amount':r'razem|zaplat|brutto|suma|nalezn|karta|gotowk',
           'supplier':r'sprzedawca|wystawca|nip|sp\. z o|spolka|sp\.z'}[options.field]
    for row in records:
        scan=row['scan']
        if scan['values'].get(options.field) is not None:continue
        samples=[];lines=scan['text'].splitlines()
        for i,line in enumerate(lines):
            if re.search(label,fold(line)):
                value=mask(line)
                if i+1<len(lines) and not re.search(r'\d',line) and re.search(r'\d',lines[i+1]):value+=' => '+mask(lines[i+1])
                samples.append(value[:130])
        if samples:patterns.update(set(samples))
    for value,n in patterns.most_common(24):print(n,value)
if __name__=='__main__':main()
