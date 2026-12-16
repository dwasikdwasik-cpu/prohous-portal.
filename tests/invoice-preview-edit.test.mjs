import test from 'node:test';
import assert from 'node:assert/strict';
import {previewChanges, savePreview} from '../lib/invoice-preview-edit.mjs';

const draft = {id:'doc-1', investment_id:'inv-1', category:'faktury', deleted_at:null, title:'Skan',
  published:false, invoice_number:null, supplier:null, invoice_date:null, gross_amount:null, currency:'PLN',
  accounting_status:'needs_review', auto_book:false};

function form(extra = {}) {
  const values = {title:'Skan', currency:'PLN', ...extra};
  const data = new FormData();
  for (const [field, value] of Object.entries(values)) data.set(field, value);
  return data;
}

function table(row, afterWrite = () => {}) {
  let changes, filters = [];
  return {
    from(name) { assert.equal(name, 'documents');filters = [];return this },
    update(values) { changes = values;filters = [];return this },
    eq(key, value) { filters.push([key, value]);return this },
    is(key, value) { assert.equal(value,null);filters.push([key, value]);return this },
    select(field) { assert.ok(['id','*','accounting_status'].includes(field));return this },
    async single() {
      if (!filters.every(([field,value]) => (row[field] ?? null) === value)) return {error:{message:'not found'}};
      return {data:structuredClone(row)};
    },
    async maybeSingle() {
      if (!filters.every(([field,value]) => (row[field] ?? null) === value)) return {data:null};
      Object.assign(row, changes);afterWrite(row);
      return {data:{id:row.id}};
    }
  };
}

test('partial save, then atomic publication of fields on the same document', async()=>{
  const row = {...draft}, client = table(row);
  await savePreview(client, {...row}, form({supplier:'Sprzedawca testowy'}), false);
  assert.equal(row.published, false);
  const fields = form({supplier:row.supplier, invoice_number:'TEST/1', invoice_date:'2026-12-07', gross_amount:'1 234,56'});
  const changes = await savePreview(client, {...row}, fields, true);
  assert.deepEqual(changes, {invoice_number:'TEST/1',invoice_date:'2026-12-07',gross_amount:1234.56,published:true});
  assert.equal(row.gross_amount,1234.56);
  assert.equal(row.published,true);
});

test('rejects invalid numbers and incomplete publication before writing anything', async()=>{
  const db = {from(){assert.fail('unexpected write')}};
  for (const bad of ['12,345','-1','1e3','1.2.3']) {
    await assert.rejects(savePreview(db,draft,form({gross_amount:bad}),true), /kwotę brutto/i);
  }
  await assert.rejects(savePreview(db,draft,form(),true), /Do publikacji/);
  assert.throws(()=>previewChanges(draft,form({invoice_date:'2026-02-31'}),false), /datę wystawienia/);
});

test('stale or moved, deleted, or reclassified document cannot be published', async()=>{
  for (const change of [{title:'Nowa nazwa'}, {investment_id:'inv-2'}, {deleted_at:'2026-12-07'}, {category:'inne'}, {published:true}, {accounting_status:'booked'}]) {
    const row = {...draft,...change}, original = {...row};
    await assert.rejects(savePreview(table(row),draft,form({invoice_number:'TEST',invoice_date:'2026-01-01',gross_amount:'1'}),true), /zmieniła się/);
    assert.deepEqual(row,original);
  }
});

test('booked document publishes without financial changes and saving a published invoice keeps its status', ()=>{
  assert.deepEqual(previewChanges({...draft,accounting_status:'booked'},form({title:'Poprawiona nazwa',gross_amount:'99'}),true),{title:'Poprawiona nazwa',published:true});
  const published = {...draft,published:true};
  assert.deepEqual(previewChanges(published,form({title:'Nazwa'}),false),{title:'Nazwa'});
});

import {readAmount, saveInvoice, saveDetails, applyUploadScan, reviewValues,
  verifyReview, documentVersion} from '../lib/invoice-preview-edit.mjs';
import {finishScan} from '../lib/purchase-text.mjs';
import {accountingMessage} from '../lib/accounting-status.mjs';

const manual = {invoice_number:'FV/TEST/16',invoice_date:'2026-12-16',supplier:'Sklep testowy',
  currency:'PLN',gross_amount:'1 234,56'};
const parsed = {invoice_number:'OCR/9',invoice_date:'2026-12-06',supplier:'Błąd odczytu',
  currency:'PLN',gross_amount:123.45,auto_book:true,accounting_note:'OCR'};
const upload = {...draft,accounting_status:'pending',storage_path:'test.pdf',content_sha256:'a'.repeat(64)};

test('Polish amounts preserve cents and reject ambiguous formatting',()=>{
  for (const value of ['1 234,56','1.234,56','1\u00a0234.56','1\u202f234,56','1234.56','1234,56']) {
    assert.equal(readAmount(value),1234.56);
  }
  assert.equal(readAmount('  '),null);
  for (const value of ['123,456','1.234','2.3.4','-21','12 34','1 2,35','1e3','1,0,0','NaN','0x10','1234567890123']) {
    assert.throws(()=>readAmount(value),/kwotę brutto/i);
  }
});

test('manual draft, correction, refresh, rescan, and explicit publication use stored values',async()=>{
  const row = {...upload,accounting_status:'needs_review',purchase_scan:{values:parsed,details:{seller:{name:parsed.supplier}}}};
  const db = table(row);
  await applyUploadScan(db,upload,parsed,upload.content_sha256,true);
  assert.equal(row.published,false);
  assert.equal(row.auto_book,false);
  const oldKey = documentVersion(row);
  const {fresh} = await saveInvoice(db,{...row},form(manual),false);
  assert.notEqual(documentVersion(fresh),oldKey);
  assert.equal(fresh.invoice_number,manual.invoice_number);
  assert.equal(fresh.invoice_date,manual.invoice_date);
  assert.equal(fresh.supplier,manual.supplier);
  assert.equal(fresh.gross_amount,1234.56);
  assert.equal(fresh.purchase_scan.details.seller.name,parsed.supplier);
  row.purchase_scan=finishScan([{text:'Faktura VAT nr TEST/12/2026\nDo zapłaty: 999,00 PLN',digital:false}]).scan;
  assert.equal(documentVersion(row),documentVersion(fresh));
  const result=await saveInvoice(db,fresh,form(manual),true);
  assert.equal(result.fresh.published,true);
  assert.equal(result.fresh.auto_book,false);
  assert.equal(result.fresh.gross_amount,1234.56);
  assert.equal(result.fresh.supplier,manual.supplier);
});

test('late OCR never overwrites a concurrent manual correction, publication or booking',async()=>{
  for (const update of [{supplier:'Ręcznie'},{gross_amount:101},{invoice_number:'X'},{invoice_date:'2026-11-18'},
    {accounting_status:'booked'},{content_sha256:'b'.repeat(64)},{storage_path:'other.pdf'},
    {deleted_at:'2026-12-16'},{investment_id:'other'},{published:true},{auto_book:true}]) {
    const row={...upload,accounting_status:'needs_review',...update}, before={...row};
    await assert.rejects(applyUploadScan(table(row),upload,parsed,upload.content_sha256,false),/Pominięto/);
    assert.deepEqual(row,before);
  }
});

test('ordinary first scan retains automatic booking, reads status after trigger and ignores unknown OCR keys',async()=>{
  const row={...upload,accounting_status:'needs_review'};
  const db=table(row,current=>{if(current.auto_book)current.accounting_status='booked'});
  assert.equal(await applyUploadScan(db,upload,{...parsed,published:true,investment_id:'other'},upload.content_sha256,false),'booked');
  assert.equal(row.investment_id,upload.investment_id);
  assert.equal(row.published,false);
  assert.equal(row.gross_amount,123.45);
});

test('settings use the same amounts and fail on concurrent edits or mismatched readback',async()=>{
  const values=form({...manual,category:'faktury'});
  const row={...draft};
  const db=table(row,r=>{r.gross_amount='1234.56';r.accounting_status='booked'});
  const fresh=await saveDetails(db,draft,values);
  assert.equal(fresh.gross_amount,'1234.56');
  assert.equal(fresh.accounting_status,'booked');
  await assert.rejects(saveDetails(db,draft,form({...manual,category:'faktury',gross_amount:'8'})),/zmieniła się/);
  assert.equal(row.gross_amount,'1234.56');
  await assert.rejects(saveDetails(table({...draft},r=>{r.supplier='old'}),draft,values),/potwierdzić/);
  await assert.rejects(saveInvoice(table({...draft},r=>{r.gross_amount=2}),draft,form(manual),false),/potwierdzić/);
  await assert.rejects(saveDetails(table({...draft}),draft,form({...manual,category:'faktury',gross_amount:'2,999'})),/kwotę/);
});

test('editing a published invoice can clear an OCR seller and stale note without automatic booking',async()=>{
  const row={...draft,...parsed,published:true};
  const {fresh}=await saveInvoice(table(row),{...row},form({...manual,supplier:''}),false);
  assert.equal(fresh.supplier,null);
  assert.equal(fresh.accounting_note,null);
  assert.equal(fresh.auto_book,false);
  assert.equal(fresh.published,true);
});

test('explicit booking validates amount and PLN, observes duplicate status without a second charge',async()=>{
  for (const invalid of [{gross_amount:'0'},{currency:'OTHER'},{invoice_number:' '}]) {
    assert.throws(()=>previewChanges(draft,form({...manual,...invalid}),false,true),/księgowania/);
  }
  const row={...draft};
  let calls=0;
  const db=table(row,r=>{calls++;assert.equal(r.auto_book,true);r.accounting_status='duplicate'});
  const {fresh}=await saveInvoice(db,{...row},form(manual),true,true);
  assert.equal(calls,1);
  assert.match(accountingMessage(fresh),/Duplikat/);
  assert.equal(fresh.published,true);
});

test('booked fields remain locked in settings and preview even with forged inputs',async()=>{
  const locked={...draft,...parsed,accounting_status:'booked'};
  const row={...locked};
  await saveDetails(table(row),locked,form({...manual,title:'Inna nazwa'}));
  assert.deepEqual(row,{...locked,title:'Inna nazwa'});
  await saveInvoice(table(row),{...row},form(manual),true,true);
  assert.deepEqual(row,{...locked,published:true});
});

test('intake verifies every reviewed value and the target before assignment',()=>{
  const values=reviewValues(form({...manual,investment_id:'INV'}));
  const saved={...values,gross_amount:'1234.56',assigned_investment_id:'INV'};
  verifyReview(saved,values);
  for (const key of ['invoice_date','invoice_number','gross_amount','currency','supplier','assigned_investment_id']) {
    assert.throws(()=>verifyReview({...saved,[key]:null},values),/Wstrzymano/);
  }
  assert.throws(()=>reviewValues(form({...manual,investment_id:'INV',gross_amount:'0'})),/dodatnią/);
});
