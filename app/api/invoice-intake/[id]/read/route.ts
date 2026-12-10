import {NextRequest} from 'next/server';
import {authorize} from '../../../../../lib/server';
import {item,stageScan,intakeError} from '../../../../../lib/invoice-intake-server';
import {scanPurchase} from '../../../../../lib/native-purchase-scan.mjs';
export const runtime='nodejs';
export const maxDuration=300;
export async function POST(req:NextRequest,{params}:{params:Promise<{id:string}>}){
  try{
    const {db}=await authorize(req,'invoice-intake'),q=await item(db,(await params).id);
    const staged=await stageScan(db,q);
    const {parsed,scan}=await scanPurchase(staged.bytes);
    const saved=await db.rpc('save_intake_purchase_scan',{p_id:q.id,p_hash:staged.item.content_sha256,p_scan:scan});
    if(saved.error)throw Error('Nie udało się zapisać treści odczytu. Ponów próbę.');
    return Response.json({parsed,text:scan.text,needs_ocr:false},{headers:{'Cache-Control':'private, no-store'}});
  }catch(e){return intakeError(e)}
}
