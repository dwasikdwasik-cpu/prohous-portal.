"""Integrate with the installed portal while preserving deployment-specific UI."""
from pathlib import Path

def swap(text, old, new):
    if new in text:
        return text
    if text.count(old) != 1:
        raise ValueError('Nie rozpoznano fragmentu wersji portalu: '+old[:85])
    return text.replace(old, new)

def integrate(name, code):
    if name=='app/page.tsx':
        code=swap(code, "import ClientInvoicePreview from './ClientInvoicePreview';", """import ClientInvoicePreview from './ClientInvoicePreview';
import PurchaseBackfill from './PurchaseBackfill';
import {matchesPurchase} from '../lib/purchase-text.mjs';""")
        code=swap(code,"  const {readInvoice}=await import('../lib/invoice-reader');","  const response=await api('/api/document/'+documentId+'/scan',{});")
        code=swap(code,"const result=await readInvoice(file,text=>setMessage(text),category);","const {parsed:result}=await response.json();")
        code=swap(code,"items.filter(d=>[d.title,d.invoice_number,d.supplier].join(' ').toLowerCase().includes(search.toLowerCase()))","items.filter(d=>matchesPurchase(d,search,showInvoices))")
        code=swap(code,'placeholder="Szukaj nazwy, numeru, dostawcy…"','placeholder="Szukaj numeru, NIP-u, towaru, kwoty lub treści…"')
        code=swap(code,'{tab===\'faktury\'&&<button disabled={busy||!listedInvoices.length}',"""{financeAdmin&&!previewClientId&&tab==='faktury'&&<PurchaseBackfill scan={id=>api('/api/document/'+id+'/scan',{})} refresh={refresh}/>}
          {tab==='faktury'&&<button disabled={busy||!listedInvoices.length}""")
        code=swap(code,"<small>{d.supplier||''}</small>","<small>{d.purchase_scan?.details?.seller?.name || d.supplier || ''}</small>")
        code=swap(code,"<small>{d.purchase_scan?.details?.seller?.name || d.supplier || ''}</small></td>", "<small>{d.purchase_scan?.details?.seller?.name || d.supplier || ''}</small>{d.purchase_scan?.warnings?.length>0&&<small>Odczyt do sprawdzenia</small>}</td>")
        code=swap(code,'<option value="faktury">Faktury</option>','<option value="faktury">Faktury i paragony</option>') if code.count('<option value="faktury">Faktury</option>')==1 else code
    elif name=='app/ClientInvoicePreview.tsx':
        code=swap(code,"import DocumentPreview from './DocumentPreview';","import DocumentPreview from './DocumentPreview';\nimport PurchaseScanDetails from './PurchaseScanDetails';")
        code=swap(code,'<h3>Dane faktury</h3>','<h3>Dane faktury</h3>\n      <PurchaseScanDetails scan={invoice.purchase_scan} stored={invoice}/>')
    elif name=='app/api/drive/sync/route.ts':
        code=swap(code,"f.mimeType.startsWith('image/')?'zdjecia':/faktur|invoice|_ksef_/i.test(f.name)?'faktury':'inne'","/faktur|invoice|_ksef_|paragon|receipt|pro[ _-]?forma/i.test(f.name)?'faktury':f.mimeType.startsWith('image/')?'zdjecia':'inne'")
        code=swap(code,"import {NextRequest} from 'next/server';","import {NextRequest} from 'next/server';\nimport {POST as scanDocument} from '../../document/[id]/scan/route';")
        code=swap(code,"let page:string|undefined,scanned=0,added=0;","let page:string|undefined,scanned=0,added=0;\n const newPurchases:string[]=[];")
        code=swap(code,"ignoreDuplicates:true}).select('id');if(error)throw error;added+=saved?.length||0;", """ignoreDuplicates:true}).select('id,category');if(error)throw error;added+=saved?.length||0;
    for(const row of saved||[]){if(row.category==='faktury')newPurchases.push(row.id);}""")
        code=swap(code,"return Response.json({scanned,added,message:", """let read=0;for(const id of newPurchases){
   const response=await scanDocument(req,{params:Promise.resolve({id})});
   if(response.ok)read++;
 }
 return Response.json({scanned,added,message:""")
        code=swap(code,"Sprawdzono także podfoldery.","Sprawdzono także podfoldery. Odczytano dokumenty zakupowe: ${read}/${newPurchases.length}.")
    return code

if __name__=='__main__':
    for name in ['app/page.tsx','app/ClientInvoicePreview.tsx','app/api/drive/sync/route.ts']:
        p=Path(name);p.write_text(integrate(name,p.read_text()))
