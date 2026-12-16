'use client';
import {useRef, useState, type FormEvent} from 'react';
import DocumentPreview from './DocumentPreview';
import PurchaseScanDetails from './PurchaseScanDetails';
import {db} from '../lib/supabase';
import {accountingMessage} from '../lib/accounting-status.mjs';
import {saveInvoice} from '../lib/invoice-preview-edit.mjs';

type Invoice = Record<string, any>;
type Props = {
  file: Blob;
  title: string;
  filename: string;
  invoice?: Invoice;
  investmentName?: string;
  invoicesVisible: boolean;
  onClose: () => void;
  onSaved: (message: string, corrected: boolean, fresh: Invoice) => Promise<void>;
};

export default function ClientInvoicePreview({file, title, filename, invoice, investmentName, invoicesVisible, onClose, onSaved}: Props) {
  const saving = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const booked = invoice?.accounting_status === 'booked';
  const published = invoice?.published === true;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!invoice || saving.current) return;
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const book = button?.value === 'book' && !booked;
    const publish = (button?.value === 'publish' || book) && !published;
    const form = new FormData(event.currentTarget);
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      const {changes, fresh} = await saveInvoice(db, invoice, form, publish, book);
      let result = publish ? 'Opublikowano fakturę.' : published ? 'Zapisano zmiany faktury.' : 'Zapisano szkic faktury.';
      if (publish || published) result += invoicesVisible ? ' Faktura jest widoczna w panelu klienta.' : ' Faktury są ukryte w ustawieniach tej inwestycji.';
      const corrected = ['invoice_number', 'invoice_date', 'gross_amount', 'currency', 'supplier'].some(field => field in changes);
      result += ' ' + accountingMessage(fresh);
      await onSaved(result, corrected, fresh);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Nie udało się zapisać faktury.');
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return <DocumentPreview file={file} title={title} filename={filename} onClose={() => {if (!saving.current) onClose()}}>
    {invoice && <form className="intake-review invoice-mobile-form" onSubmit={submit} aria-busy={busy}>
      <style>{`
        @media (max-width:900px) {
          dialog.document-preview.with-editor[open]:has(.invoice-mobile-form) {
            display:flex; flex-direction:column; height:94dvh; max-height:94dvh; overflow:hidden;
          }
          .document-preview:has(.invoice-mobile-form) .preview-toolbar { flex:none; padding:6px 10px; }
          .document-preview:has(.invoice-mobile-form) .preview-toolbar h2 { font-size:16px; overflow-wrap:anywhere; }
          .document-preview:has(.invoice-mobile-form) .preview-workspace {
            display:grid; grid-template-columns:minmax(0,1fr); grid-template-rows:minmax(0,38%) minmax(0,1fr);
            flex:1; min-height:0; align-items:stretch;
          }
          .document-preview:has(.invoice-mobile-form) .preview-document {
            min-height:0; overflow:auto; display:flex; flex-direction:column;
          }
          .document-preview:has(.invoice-mobile-form) .preview-document iframe,
          .document-preview:has(.invoice-mobile-form) .preview-content {
            flex:1; min-height:0!important; height:100%!important; max-height:100%!important; width:100%;
          }
          .document-preview:has(.invoice-mobile-form) .preview-pagination { flex:none; padding:2px 6px; }
          .document-preview:has(.invoice-mobile-form) .preview-editor {
            min-height:0; max-height:none; overflow:auto; padding:10px 14px; overscroll-behavior:contain;
          }
          .invoice-mobile-form input,.invoice-mobile-form select { font-size:16px; }
          .invoice-mobile-form h3,.invoice-mobile-form p { margin:0; }
        }
      `}</style>
      <h3>Dane faktury</h3>
      <small>Na liście pojawią się dane z formularza. Ponowny odczyt służy do porównania.</small>
      <PurchaseScanDetails scan={invoice.purchase_scan} stored={invoice}/>
      <p>{investmentName} · {published ? 'Opublikowana' : 'Szkic'}</p>
      <fieldset disabled={busy} style={{display:'grid',gap:10,border:0,padding:0,margin:0,minWidth:0}}>
      <label>Numer faktury<input name="invoice_number" defaultValue={invoice.invoice_number ?? ''} readOnly={booked}/></label>
      <label>Sprzedawca<input name="supplier" defaultValue={invoice.supplier ?? ''} readOnly={booked}/></label>
      <label>Data wystawienia<input name="invoice_date" type="date" defaultValue={invoice.invoice_date ?? ''} readOnly={booked}/></label>
      <div className="form-row">
        <label>Kwota brutto<input name="gross_amount" inputMode="decimal" defaultValue={String(invoice.gross_amount ?? '').replace('.', ',')} readOnly={booked}/></label>
        <label>Waluta<select name="currency" defaultValue={invoice.currency ?? 'PLN'} disabled={booked}>
          <option value="PLN">PLN</option><option value="OTHER">Inna waluta</option><option value="UNKNOWN">Do sprawdzenia</option>
          {invoice.currency && !['PLN', 'OTHER', 'UNKNOWN'].includes(invoice.currency) && <option>{invoice.currency}</option>}
        </select></label>
      </div>
      <label>Nazwa dokumentu<input name="title" defaultValue={invoice.title} required/></label>
      </fieldset>
      {booked && <small>Faktura zaksięgowana. Dane rozliczeniowe są zablokowane.</small>}
      {!booked && <small>Zapis i publikacja nie księgują zmian. Aby rozliczyć wydatek w PLN, wybierz przycisk z księgowaniem.</small>}
      {!invoicesVisible && <p className="notice">Faktury są ukryte dla tego klienta w ustawieniach inwestycji.</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      <div className="actions">
        {!published && <button className="secondary" type="submit" value="draft" disabled={busy}>Zapisz szkic</button>}
        <button type="submit" value="publish" disabled={busy}>{busy ? 'Zapisywanie…' : published ? 'Zapisz zmiany' : 'Zapisz i opublikuj'}</button>
        {!booked && <button type="submit" value="book" disabled={busy}>{published ? 'Zapisz i zaksięguj' : 'Zapisz, opublikuj i zaksięguj'}</button>}
      </div>
    </form>}
  </DocumentPreview>;
}
