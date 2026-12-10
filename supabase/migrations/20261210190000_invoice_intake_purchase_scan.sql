begin;
alter table public.documents add column if not exists purchase_scan jsonb;
alter table public.invoice_intake add column if not exists purchase_scan jsonb;
create or replace function public.copy_intake_purchase_scan() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  if new.source_intake_id is not null then
    select purchase_scan into new.purchase_scan from public.invoice_intake
    where id=new.source_intake_id and target_document_id=new.id and assigned_investment_id=new.investment_id;
  end if;
  return new;
end $$;
revoke all on function public.copy_intake_purchase_scan() from public, anon, authenticated;
drop trigger if exists copy_intake_purchase_scan on public.documents;
create trigger copy_intake_purchase_scan before insert on public.documents
for each row when (new.source_intake_id is not null) execute function public.copy_intake_purchase_scan();
create or replace function public.save_intake_purchase_scan(p_id uuid,p_hash text,p_scan jsonb)
returns void language plpgsql security definer set search_path='' as $$
begin
  if not private.is_invoice_operator() or jsonb_typeof(p_scan) is distinct from 'object'
    or nullif(p_scan->>'text','') is null or octet_length(p_scan::text)>16000000 then
    raise exception 'Odmowa zapisu odczytu';
  end if;
  update public.invoice_intake set purchase_scan=p_scan where id=p_id and content_sha256=p_hash and deleted_at is null and document_id is null;
  if not found then raise exception 'Skan zmienił się podczas odczytu';end if;
end $$;
revoke all on function public.save_intake_purchase_scan(uuid,text,jsonb) from public,anon;
grant execute on function public.save_intake_purchase_scan(uuid,text,jsonb) to authenticated;
create or replace function public.clear_stale_purchase_scan() returns trigger
language plpgsql set search_path='' as $$
begin
  if new.category not in ('faktury','platnosci') or row(new.storage_path,new.drive_file_id,new.investment_id)
    is distinct from row(old.storage_path,old.drive_file_id,old.investment_id) then new.purchase_scan=null; end if;
  return new;
end $$;
revoke all on function public.clear_stale_purchase_scan() from public,anon,authenticated;
drop trigger if exists clear_stale_purchase_scan on public.documents;
create trigger clear_stale_purchase_scan before update of category,storage_path,drive_file_id,investment_id
on public.documents for each row execute function public.clear_stale_purchase_scan();
notify pgrst, 'reload schema';
commit;
