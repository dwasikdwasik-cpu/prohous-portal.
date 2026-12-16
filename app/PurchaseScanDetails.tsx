'use client';
import {useState} from 'react';
import {db} from '../lib/supabase';
export default function PurchaseScanDetails({scan:initial,stored}:{scan?:Record<string,any>,stored:Record<string,any>}) {
  const [scan,setScan]=useState(initial),[busy,setBusy]=useState(false),[notice,setNotice]=useState('');
  async function reread(){
    setBusy(true);setNotice('');
    try{
      const {data}=await db.auth.getSession();
      const response=await fetch('/api/document/'+stored.id+'/scan',{method:'POST',headers:{Authorization:'Bearer '+(data.session?.access_token||'')}});
      const result=await response.json();if(!response.ok)throw Error(result.error||'Błąd odczytu.');
      const fresh=await db.from('documents').select('purchase_scan').eq('id',stored.id).single();
      if(fresh.error)throw fresh.error;
      setScan(fresh.data.purchase_scan);setNotice('Odczyt zaktualizowany. Pola formularza pozostały bez zmian.');
    }catch(error){setNotice(error instanceof Error?error.message:'Nie udało się odczytać dokumentu.');}
    finally{setBusy(false);}
  }
  const action=<><button type="button" className="secondary" disabled={busy} onClick={reread}>{busy?'Trwa odczyt…':'Odczytaj oryginał ponownie'}</button><span role="status">{notice}</span></>;
  if(!scan)return action;
  const d=scan.details||{},values=scan.values||{};
  const rows=[
    ['Rodzaj',d.kind],['Numer',values.invoice_number],['Data wystawienia',values.invoice_date],
    ['Sprzedawca',d.seller?.name],['NIP sprzedawcy',d.seller?.nip],['Nabywca',d.buyer?.name],['NIP nabywcy',d.buyer?.nip],
    ['Data sprzedaży',d.sale],['Termin płatności',d.due],['Netto',d.net],['VAT',d.vat],['Brutto',values.gross_amount],['Waluta',values.currency],
    ['Stawki VAT',d.rates?.join(', ')],['Płatność',d.payment?.join(', ')],['Numer wydruku',d.printed],['Numer transakcji',d.transaction],['Numer KSeF',d.ksef],['Rachunek',d.account]
  ];
  return <details><summary>Odczyt OCR do porównania ({scan.pages} str.)</summary>
    {d.seller?.name && stored.supplier && stored.supplier!==d.seller.name && <p>Sprzedawca na skanie różni się od zapisu w kartotece.</p>}
    {action}<dl>{rows.filter(([,v])=>v!=null && v!=='').map(([key,v])=><div key={key}><dt>{key}</dt><dd>{String(v)}</dd></div>)}</dl>
    {d.items?.length>0 && <details><summary>Pozycje dokumentu</summary><pre style={{whiteSpace:'pre-wrap'}}>{d.items.join('\n')}</pre></details>}
    {scan.warnings?.map((w:string)=><p key={w}>{w}</p>)}
    <details><summary>Pełny tekst dokumentu</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{scan.text}</pre>
    {scan.additional?.map((a:{page:number,text:string})=><pre key={a.page} style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{a.text}</pre>)}</details>
  </details>;
}
