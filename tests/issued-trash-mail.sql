-- Exercise both email lookups without sending messages.
create function private.queue_invoice_mail() returns trigger language plpgsql as $$
begin
 perform 1 from private.prohouse_issued_invoices i where i.id=new.invoice_id;
 return new;
end $$;
create function public.claim_invoice_mail() returns int language plpgsql security definer set search_path='' as $$
declare n int;
begin
 perform 1 from private.prohouse_invoice_terms t join private.prohouse_issued_invoices i on i.id=t.invoice_id;
 select count(*) into n from private.prohouse_invoice_terms t join private.prohouse_issued_invoices i on i.id=t.invoice_id;
 return n;
end $$;
