import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {managementFixture} from './management-fixture.mjs';

test('ponowny odczyt historycznej faktury nie zmienia kwoty, liczby zapisów ani opublikowania',async()=>{
  const {db,ids,asUser}=await managementFixture();
  try{
    await db.exec(await readFile('supabase/migrations/20261210190000_invoice_intake_purchase_scan.sql','utf8'));
    const inv=(await db.query("insert into investments(name,client_id) values('Próba',$1) returning id",[ids[2]])).rows[0].id;
    await asUser(0,async()=>{
      const doc=(await db.query("insert into documents(investment_id,category,title,drive_file_id,invoice_number,invoice_date,supplier,gross_amount,currency,auto_book,published) values($1,'faktury','Test','testfile00001','FV/12','2026-12-10','Zapis pierwotny',123,'PLN',true,true) returning id",[inv])).rows[0].id;
      const snapshot=async()=>(await db.query('select d.gross_amount,d.supplier,d.accounting_status,d.published,(select count(*) from ledger_entries where document_id=d.id) as entries from documents d where d.id=$1',[doc])).rows[0];
      const before=await snapshot();assert.equal(Number(before.entries),1);
      const scan={version:1,text:'Klej budowlany',details:{seller:{name:'Sklep Testowy'}}};
      for(let n=0;n<2;n++)await db.query('update documents set purchase_scan=$1::jsonb where id=$2',[JSON.stringify(scan),doc]);
      assert.deepEqual(await snapshot(),before);
      assert.equal((await db.query("select purchase_scan->>'text' as content from documents where id=$1",[doc])).rows[0].content,'Klej budowlany');
    });
  }finally{await db.close();}
});
