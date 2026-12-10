'use client';
import {useRef,useState} from 'react';
import {db} from '../lib/supabase';

type Props={scan:(id:string)=>Promise<Response>,refresh:()=>Promise<void>};
export default function PurchaseBackfill({scan,refresh}:Props) {
  const running=useRef(false),[busy,setBusy]=useState(false),[info,setInfo]=useState(''),[errors,setErrors]=useState<string[]>([]);
  async function run(retry=false){
    if(running.current)return;running.current=true;setBusy(true);setErrors([]);
    const failures:string[]=[];let done=0,partial=0,after='';
    try{
      while(true){
        let query=db.from('documents').select('id,title,fields:purchase_scan->values,revision:purchase_scan->version').in('category',['faktury','platnosci']).is('deleted_at',null).order('id').limit(50);
        query=retry?query.not('purchase_scan','is',null):query.is('purchase_scan',null);
        if(after)query=query.gt('id',after);
        const {data,error}=await query;if(error)throw error;
        if(!data?.length)break;
        for(const row of data){
          after=row.id;
          const fields=row.fields as Record<string,unknown>|null;
          if(retry && (Number(row.revision)>=3||['invoice_number','invoice_date','gross_amount','supplier'].every(k=>fields?.[k]!=null)))continue;
          setInfo('Odczyt: '+row.title);
          try{const response=await scan(row.id),result=await response.json();done++;if(result.warnings?.length)partial++;}
          catch(e){failures.push(row.title+' — '+(e instanceof Error?e.message:'Błąd odczytu'));}
        }
      }
      setInfo('Odczytano: '+done+'. Ze stronami do sprawdzenia: '+partial+'. Błędy: '+failures.length+'.');
    }catch(e){setInfo('Przerwano odczyt: '+(e instanceof Error?e.message:'Błąd połączenia'));}
    finally{setErrors(failures);running.current=false;setBusy(false);await refresh();}
  }
  return <div><button type="button" className="secondary" disabled={busy} onClick={()=>run()}>Odczytaj zaległe faktury i paragony wszystkich inwestycji</button> <button type="button" className="secondary" disabled={busy} onClick={()=>run(true)}>Ponów niepełne odczyty starszej wersji</button>
    <p role="status">{info}</p>{errors.length>0&&<details><summary>Dokumenty do ponowienia ({errors.length})</summary><ul>{errors.map((e,i)=><li key={i}>{e}</li>)}</ul></details>}</div>;
}
