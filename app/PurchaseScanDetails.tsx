'use client';
export default function PurchaseScanDetails({scan,stored}:{scan?:Record<string,any>,stored:Record<string,any>}) {
  if(!scan)return null;
  const d=scan.details||{},values=scan.values||{};
  const rows=[
    ['Rodzaj',d.kind],['Numer',values.invoice_number],['Data wystawienia',values.invoice_date],
    ['Sprzedawca',d.seller?.name],['NIP sprzedawcy',d.seller?.nip],['Nabywca',d.buyer?.name],['NIP nabywcy',d.buyer?.nip],
    ['Data sprzedaży',d.sale],['Termin płatności',d.due],['Netto',d.net],['VAT',d.vat],['Brutto',values.gross_amount],['Waluta',values.currency],
    ['Stawki VAT',d.rates?.join(', ')],['Płatność',d.payment?.join(', ')],['Numer KSeF',d.ksef],['Rachunek',d.account]
  ];
  return <details><summary>Dane odczytane z oryginału ({scan.pages} str.)</summary>
    {d.seller?.name && stored.supplier && stored.supplier!==d.seller.name && <p>Sprzedawca na skanie różni się od zapisu w kartotece.</p>}
    <dl>{rows.filter(([,v])=>v!=null && v!=='').map(([key,v])=><div key={key}><dt>{key}</dt><dd>{String(v)}</dd></div>)}</dl>
    {d.items?.length>0 && <details><summary>Pozycje dokumentu</summary><pre style={{whiteSpace:'pre-wrap'}}>{d.items.join('\n')}</pre></details>}
    {scan.warnings?.map((w:string)=><p key={w}>{w}</p>)}
    <details><summary>Pełny tekst dokumentu</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{scan.text}</pre>
    {scan.additional?.map((a:{page:number,text:string})=><pre key={a.page} style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{a.text}</pre>)}</details>
  </details>;
}
