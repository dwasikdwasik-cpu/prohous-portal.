'use client';
import {useRef, useState, type FormEvent} from 'react';
import DocumentPreview from './DocumentPreview';
import {db} from '../lib/supabase';
import {savePreview} from '../lib/invoice-preview-edit.mjs';

type Invoice = Record<string, any>;
type Props = {
  file: Blob;
  title: string;
  filename: string;
  invoice?: Invoice;
  investmentName?: string;
  invoicesVisible: boolean;
  onClose: () => void;
  onSaved: (message: string, corrected: boolean) => Promise<void>;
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
    const publish = button?.value === 'publish' && !published;
    const form = new FormData(event.currentTarget);
    saving.current = true;
    setBusy(true);
    setError('');
    try {
      const changes = await savePreview(db, invoice, form, publish);
      let result = publish ? 'Opublikowano fakturę.' : published ? 'Zapisano zmiany faktury.' : 'Zapisano szkic faktury.';
      if (publish || published) result += invoicesVisible ? ' Faktura jest widoczna w panelu klienta.' : ' Faktury są ukryte w ustawieniach tej inwestycji.';
      const corrected = ['invoice_number', 'invoice_date', 'gross_amount', 'currency', 'supplier'].some(field => field in changes);
      await onSaved(result, corrected);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Nie udało się zapisać faktury.');
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  return <DocumentPreview file={file} title={title} filename={filename} onClose={() => {if (!saving.current) onClose()}}>
    {invoice && <form className="intake-review" onSubmit={submit} aria-busy={busy}>
      <h3>Dane faktury</h3>
      <p>{investmentName} · {published ? 'Opublikowana' : 'Szkic'}</p>
      <label>Nazwa dokumentu<input name="title" defaultValue={invoice.title} required/></label>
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
      {booked && <small>Faktura zaksięgowana. Dane rozliczeniowe są zablokowane.</small>}
      {!booked && invoice.auto_book && <small>Dla tej faktury jest włączone automatyczne księgowanie.</small>}
      {!invoicesVisible && <p className="notice">Faktury są ukryte dla tego klienta w ustawieniach inwestycji.</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      <div className="actions">
        {!published && <button className="secondary" type="submit" value="draft" disabled={busy}>Zapisz szkic</button>}
        <button type="submit" value="publish" disabled={busy}>{busy ? 'Zapisywanie…' : published ? 'Zapisz zmiany' : 'Zapisz i opublikuj'}</button>
      </div>
    </form>}
  </DocumentPreview>;
}
