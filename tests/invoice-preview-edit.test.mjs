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

function table(row) {
  let changes, filters = [];
  return {
    from(name) { assert.equal(name, 'documents');return this },
    update(values) { changes = values;filters = [];return this },
    eq(key, value) { filters.push([key, value]);return this },
    is(key, value) { filters.push([key, value]);return this },
    select(field) { assert.equal(field, 'id');return this },
    async maybeSingle() {
      if (!filters.every(([field,value]) => row[field] === value)) return {data:null};
      Object.assign(row, changes);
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
