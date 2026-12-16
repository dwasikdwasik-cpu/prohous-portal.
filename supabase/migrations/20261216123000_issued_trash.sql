-- Keep the source PDF, terms and payment confirmations in place. The same
-- filtered view is used for client history, file access and notification jobs.
alter table private.prohouse_issued_invoices
 add column if not exists deleted_at timestamptz,
 add column if not exists deleted_by uuid;
create or replace view private.prohouse_active_invoices as
 select * from private.prohouse_issued_invoices where deleted_at is null;
revoke all on private.prohouse_active_invoices from public,anon,authenticated;

-- Retain custom term labels and locally installed mail functions. Only their
-- reads change. No dynamic identifiers or SQL are supplied by client inputs.
do $patch$
declare fn regprocedure; def text; patched text; expr text:='(from|join)([[:space:]]+)private[.]prohouse_issued_invoices\M';
begin
 foreach fn in array array[
   'private.prohouse_invoice_history(uuid,uuid)'::regprocedure,
   'private.prohouse_invoice_pdf(uuid,uuid,uuid)'::regprocedure,
   'private.manage_prohouse_invoice(uuid,uuid,integer,text,jsonb)'::regprocedure,
   to_regprocedure('private.queue_invoice_mail()'),
   to_regprocedure('public.claim_invoice_mail()')
 ] loop
  if fn is null then continue; end if;
  def:=pg_get_functiondef(fn);
  if def ~* expr then
   patched:=regexp_replace(def,expr,'\1\2private.prohouse_active_invoices','gi');
   if patched ~* expr or patched=def then raise exception 'Nie udało się zabezpieczyć funkcji %',fn; end if;
   execute patched;
  elsif position('private.prohouse_active_invoices' in def)=0 then
    raise exception 'Nieznana wersja funkcji %',fn;
  end if;
 end loop;
end $patch$;

-- Reusing a number is allowed once the previous file is in the trash.
-- A conflicting restore fails atomically and keeps both records intact.
create unique index if not exists prohouse_active_invoice_number on private.prohouse_issued_invoices
 (investment_id,lower(trim(number))) where deleted_at is null;
drop index if exists private.prohouse_invoice_number;

create or replace function private.prohouse_issued_trash(inv uuid) returns jsonb
language plpgsql stable security definer set search_path='' as $$
begin
 if private.is_finance_admin() is not true then raise insufficient_privilege; end if;
 perform private.check_issued_invoice_access(inv,null);
 return (select coalesce(jsonb_agg(jsonb_build_object(
   'id',i.id,'number',i.number,'issued_on',i.issued_on,'created_at',i.created_at,
   'total_cents',i.total_cents,'revision',i.revision,'deleted_at',i.deleted_at,'has_pdf',false,
   'terms',coalesce((select jsonb_agg(jsonb_build_object('id',t.id,'due_on',t.due_on,
   'cents',t.cents,'label',to_jsonb(t)->>'label','paid_at',t.paid_at) order by t.position)
   from private.prohouse_invoice_terms t where t.invoice_id=i.id),'[]'::jsonb)
 ) order by i.deleted_at desc,i.id),'[]'::jsonb)
 from private.prohouse_issued_invoices i where i.investment_id=inv and i.deleted_at is not null);
end $$;

create or replace function private.move_prohouse_invoice(inv uuid,invoice uuid,version integer,action text) returns void
language plpgsql security definer set search_path='' as $$
begin
 if private.is_finance_admin() is not true or auth.uid() is null then raise insufficient_privilege; end if;
 if action is null or action not in ('trash','restore') then raise exception 'Nieprawidłowa operacja.'; end if;
 perform 1 from public.investments where id=inv and deleted_at is null for share;
 if not found then raise exception 'Nie znaleziono aktywnej inwestycji.'; end if;
 update private.prohouse_issued_invoices i set
  deleted_at=case when action='trash' then now() end,
  deleted_by=case when action='trash' then auth.uid() end,
  revision=i.revision+1
 where i.investment_id=inv and i.id=invoice and i.revision=version
  and (i.deleted_at is null)=(action='trash');
 if not found then
  raise exception 'Stan faktury się zmienił. Sprawdź aktualną listę i spróbuj ponownie.';
 end if;
end $$;

create or replace function public.prohouse_issued_trash(inv uuid) returns jsonb
language sql stable security invoker set search_path='' as $$select private.prohouse_issued_trash(inv)$$;
create or replace function public.move_prohouse_invoice(inv uuid,invoice uuid,version integer,action text) returns void
language sql security invoker set search_path='' as $$select private.move_prohouse_invoice(inv,invoice,version,action)$$;
revoke all on function private.prohouse_issued_trash(uuid),public.prohouse_issued_trash(uuid),
 private.move_prohouse_invoice(uuid,uuid,integer,text),public.move_prohouse_invoice(uuid,uuid,integer,text) from public,anon;
grant execute on function private.prohouse_issued_trash(uuid),public.prohouse_issued_trash(uuid),
 private.move_prohouse_invoice(uuid,uuid,integer,text),public.move_prohouse_invoice(uuid,uuid,integer,text) to authenticated;
