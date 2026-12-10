import {NextRequest} from 'next/server';
import {authorize, apiError} from '../../../../../lib/server';
import {scanPurchase} from '../../../../../lib/native-purchase-scan.mjs';
import {GET as getDocument} from '../route';

export const runtime='nodejs';
export const maxDuration=300;
export async function POST(req:NextRequest,context:{params:Promise<{id:string}>}) {
  try {
    const {db}=await authorize(req,'document-management');
    const {id}=await context.params;
    const {data:doc,error}=await db.from('documents').select('id,category,investment_id,storage_path,drive_file_id,deleted_at').eq('id',id).single();
    if(error||!doc||doc.deleted_at||!['faktury','platnosci'].includes(doc.category)) throw Error('404');
    const res=await getDocument(req,context);
    const location=res.status===307?res.headers.get('location'):null;
    const original=location?await fetch(location,{cache:'no-store'}):res;
    if(!original.ok) throw Error('Nie można pobrać oryginału.');
    const {parsed,scan}=await scanPurchase(new Uint8Array(await original.arrayBuffer()),doc.category);
    let change=db.from('documents').update({purchase_scan:scan}).eq('id',id).eq('investment_id',doc.investment_id).eq('category',doc.category).is('deleted_at',null);
    for(const field of ['drive_file_id','storage_path'] as const) change=doc[field]==null?change.is(field,null):change.eq(field,doc[field]);
    const saved=await change.select('id').single();
    if(saved.error) throw Error('Dokument zmienił się podczas odczytu lub zapis odczytu się nie powiódł.');
    return Response.json({parsed,warnings:scan.warnings},{headers:{'Cache-Control':'private, no-store'}});
  }catch(e){
    if(e instanceof Error&&/^\d{3}$/.test(e.message))return apiError(e);
    const known=e instanceof Error&&!('code' in e)?e.message:'Nie udało się odczytać dokumentu na serwerze.';
    return Response.json({error:known},{status:422,headers:{'Cache-Control':'private, no-store'}});
  }
}
