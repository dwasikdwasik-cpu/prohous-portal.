const fields = ['invoice_number', 'supplier', 'invoice_date', 'gross_amount', 'currency'];
const original = ['id', 'investment_id', 'category', 'title', ...fields, 'published',
  'auto_book', 'accounting_status', 'storage_path', 'drive_file_id', 'content_sha256'];

function textField(form, name) {
  return String(form.get(name) ?? '').trim() || null;
}

// Accept Polish decimals and groups of three separated by spaces. Never guess
// whether a single ambiguous separator is a thousands or decimal separator.
export function readAmount(input) {
  const value = String(input ?? '').trim().replace(/[\u00a0\u202f]/g, ' ');
  if (!value) return null;
  const grouped = /^\d{1,3}(?:\.\d{3}){1,3},\d{1,2}$/.test(value);
  const number = grouped ? value.replaceAll('.', '') : value;
  if (!/^(?:\d{1,12}|\d{1,3}(?: \d{3}){1,3})(?:[,.]\d{1,2})?$/.test(number)) {
    throw Error('Wpisz kwotę brutto z dokładnością do dwóch miejsc po przecinku, np. 1 234,56.');
  }
  return Number(number.replaceAll(' ', '').replace(',', '.'));
}

function same(key, a, b) {
  return key === 'gross_amount' && a != null && b != null
    ? Number(a) === Number(b) : (a ?? null) === (b ?? null);
}

function invoiceFields(form) {
  const values = Object.fromEntries(fields.map(key => [key, textField(form, key)]));
  values.gross_amount = readAmount(values.gross_amount);
  if (!['PLN', 'OTHER', 'UNKNOWN'].includes(values.currency)) throw Error('Wybierz walutę.');
  if (values.invoice_date) {
    const date = new Date(values.invoice_date + 'T00:00:00Z');
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== values.invoice_date) {
      throw Error('Wpisz poprawną datę wystawienia.');
    }
  }
  return values;
}

function complete(values) {
  return values.invoice_number && values.invoice_date && values.gross_amount > 0;
}

export function previewChanges(document, form, publish, book = false) {
  const title = textField(form, 'title');
  if (!title) throw Error('Wpisz nazwę dokumentu.');
  const changes = {};
  if (title !== document.title) changes.title = title;
  if (document.accounting_status !== 'booked') {
    const values = invoiceFields(form);
    if (publish && !complete(values)) {
      throw Error('Do publikacji uzupełnij numer faktury, datę wystawienia i dodatnią kwotę brutto.');
    }
    for (const key of fields) {
      if (!same(key, values[key], document[key])) changes[key] = values[key];
    }
    if (book) {
      if (!complete(values) || values.currency !== 'PLN') {
        throw Error('Do księgowania uzupełnij numer, datę oraz dodatnią kwotę brutto w PLN.');
      }
      changes.auto_book = true;
      changes.accounting_note = null;
    } else if (fields.some(key => key in changes)) {
      // Keep a previous failed or incomplete reading from silently booking a correction.
      if (document.auto_book) changes.auto_book = false;
      if (document.accounting_note) changes.accounting_note = null;
    }
  }
  if (publish) changes.published = true;
  if (!Object.keys(changes).length) changes.title = title;
  return changes;
}

function unchanged(query, document, keys) {
  for (const key of keys) {
    query = document[key] == null ? query.is(key, null) : query.eq(key, document[key]);
  }
  return query.is('deleted_at', null);
}

async function commitDocument(db, document, changes) {
  const write = unchanged(db.from('documents').update(changes), document, original);
  const {data, error} = await write.select('id').maybeSingle();
  if (error) throw Error(error.message);
  if (!data) throw Error('Faktura zmieniła się lub jest już niedostępna. Odśwież listę i sprawdź dane przed ponownym zapisem.');
  // An AFTER trigger can change the accounting status after UPDATE RETURNING.
  const {data:fresh, error:readError} = await db.from('documents').select('*')
    .eq('id', document.id).eq('investment_id', document.investment_id).is('deleted_at', null).single();
  const expected = {...document, ...changes};
  if (readError || !fresh || original.some(key => key !== 'accounting_status' && !same(key, fresh[key], expected[key]))) {
    throw Error('Nie udało się potwierdzić zapisanych danych. Odśwież listę i sprawdź fakturę przed kolejną próbą.');
  }
  return fresh;
}

export async function saveInvoice(db, document, form, publish, book = false) {
  if (!['faktury','platnosci'].includes(document.category)) throw Error('Sprawdź kategorię dokumentu.');
  const changes = previewChanges(document, form, publish, book);
  const fresh = await commitDocument(db, document, changes);
  return {changes, fresh};
}

export async function savePreview(db, document, form, publish) {
  const {changes} = await saveInvoice(db, document, form, publish);
  return changes;
}

export async function saveDetails(db, document, form) {
  const title = textField(form, 'title');
  if (!title) throw Error('Wpisz nazwę dokumentu.');
  if (document.accounting_status === 'booked') return commitDocument(db, document, {title});
  const category = textField(form, 'category');
  if (!category) throw Error('Wybierz kategorię dokumentu.');
  const values = invoiceFields(form);
  return commitDocument(db, document, {title, category, ...values,
    auto_book: ['faktury','platnosci'].includes(category), accounting_note: null});
}

// Only the first scan of the new upload may populate the editable fields.
// The insert result can precede the AFTER trigger, so do not compare its status.
export async function applyUploadScan(db, inserted, parsed, hash, review) {
  if (!['faktury','platnosci'].includes(inserted.category) || !hash || inserted.content_sha256 !== hash ||
      fields.some(key => key !== 'currency' && inserted[key] != null) || inserted.auto_book ||
      (review && inserted.published)) throw Error('Nie można nadpisać danych faktury odczytem.');
  const updates = {auto_book:!review && parsed.auto_book === true,
    accounting_note:review ? 'Sprawdź dane w podglądzie przed publikacją i księgowaniem.' : parsed.accounting_note};
  for (const key of fields) if (key in parsed) updates[key] = parsed[key];
  const query = unchanged(db.from('documents').update(updates), inserted, original.filter(k => k !== 'accounting_status'));
  const {data,error} = await query.eq('accounting_status','needs_review').select('id').maybeSingle();
  if (error) throw Error(error.message);
  if (!data) throw Error('Dokument został już zmieniony. Pominięto automatyczny zapis odczytu.');
  const result = await db.from('documents').select('accounting_status').eq('id',inserted.id).single();
  if (result.error) throw Error(result.error.message);
  return result.data.accounting_status;
}

export function reviewValues(form) {
  const values = invoiceFields(form);
  const investment_id = textField(form,'investment_id');
  if (!investment_id || !complete(values)) throw Error('Wybierz inwestycję i sprawdź numer, datę oraz dodatnią kwotę brutto.');
  return {...values, investment_id};
}

export function verifyReview(saved, values) {
  if (!saved || saved.assigned_investment_id !== values.investment_id ||
      fields.some(key => !same(key, saved[key], values[key]))) {
    throw Error('Zapisane dane różnią się od formularza. Wstrzymano przypisanie faktury. Sprawdź pola.');
  }
}

export function documentVersion(doc) {
  return JSON.stringify(original.map(k => doc[k]));
}
