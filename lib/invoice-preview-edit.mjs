const editable = ['title', 'invoice_number', 'supplier', 'invoice_date', 'gross_amount', 'currency'];

function textField(form, name) {
  return String(form.get(name) ?? '').trim() || null;
}

function readAmount(input) {
  if (input === null) return null;
  const normalized = input.replace(/[ \u00a0\u202f]/g, '').replace(',', '.');
  if (!/^\d{1,12}(?:\.\d{1,2})?$/.test(normalized)) {
    throw Error('Wpisz kwotę brutto z dokładnością do dwóch miejsc po przecinku.');
  }
  return Number(normalized);
}

export function previewChanges(document, form, publish) {
  const title = textField(form, 'title');
  if (!title) throw Error('Wpisz nazwę dokumentu.');
  const values = {title};
  if (document.accounting_status !== 'booked') {
    for (const field of editable.slice(1)) values[field] = textField(form, field);
    values.gross_amount = readAmount(values.gross_amount);
    if (!values.currency) throw Error('Wybierz walutę.');
    if (values.invoice_date) {
      const date = new Date(values.invoice_date + 'T00:00:00Z');
      if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== values.invoice_date) {
        throw Error('Wpisz poprawną datę wystawienia.');
      }
    }
    if (publish && (!values.invoice_number || !values.invoice_date || values.gross_amount === null)) {
      throw Error('Do publikacji uzupełnij numer faktury, datę wystawienia i kwotę brutto.');
    }
  }
  const changes = {};
  for (const [field, value] of Object.entries(values)) {
    const original = field === 'gross_amount' && document[field] != null ? Number(document[field]) : document[field] ?? null;
    if (value !== original) changes[field] = value;
  }
  if (publish) changes.published = true;
  if (!Object.keys(changes).length) changes.title = title;
  return changes;
}

export async function savePreview(db, document, form, publish) {
  const changes = previewChanges(document, form, publish);
  let query = db.from('documents').update(changes)
    .eq('id', document.id).eq('investment_id', document.investment_id)
    .eq('category', 'faktury').is('deleted_at', null);
  for (const field of [...editable, 'published', 'accounting_status', 'auto_book']) {
    query = document[field] == null ? query.is(field, null) : query.eq(field, document[field]);
  }
  const {data, error} = await query.select('id').maybeSingle();
  if (error) throw Error(error.message);
  if (!data) throw Error('Faktura zmieniła się lub jest już niedostępna. Zamknij podgląd i otwórz ją ponownie, aby sprawdzić aktualne dane.');
  return changes;
}
