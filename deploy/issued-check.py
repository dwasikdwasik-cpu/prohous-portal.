"""Read-only deployment checks for the issued invoice module. No customer rows are read."""
from pathlib import Path
import runpy, hashlib
src=Path(__file__).resolve().parents[1]
common=runpy.run_path(str(src/'deploy/issued.py'))
sql=common['sql']
def inspect(root):
    for name in ['app/IssuedInvoices.tsx','app/IssuedInvoices.module.css']:
        content=(root/name).read_bytes()
        print(name,hashlib.sha256(content).hexdigest()[:16],flush=True)
    print(sql("""
    select 'Invoice functions: '||coalesce(string_agg(n.nspname||'.'||p.proname,', '),'none')
    from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where p.prosrc ~* 'prohouse_(issued_invoices|invoice_terms|invoice_history)' and n.nspname in ('public','private');
    select 'Triggers: '||coalesce(string_agg(tgname,', '),'none') from pg_trigger
    where tgrelid in ('private.prohouse_issued_invoices'::regclass,'private.prohouse_invoice_terms'::regclass) and not tgisinternal;
    select 'Related tables: '||coalesce(string_agg(conrelid::regclass::text,', '),'none')
    from pg_constraint where confrelid in ('private.prohouse_issued_invoices'::regclass,'private.prohouse_invoice_terms'::regclass);
    select 'Fields: '||string_agg(column_name,', ' order by ordinal_position) from information_schema.columns
    where table_schema='private' and table_name='prohouse_issued_invoices';
    """),flush=True)
if __name__=='__main__':
    import sys
    inspect(Path(sys.argv[1]))
    # Print only structure and code paths needed to exclude trashed invoices
    # from reminders. Never query invoice or delivery rows.
    print(sql("""
    select 'Mail fields: '||string_agg(column_name,', ' order by ordinal_position) from information_schema.columns
    where table_schema='private' and table_name='invoice_mail';
    select pg_get_triggerdef(oid) from pg_trigger where tgname='invoice_mail_event';
    select p.proname,md5(p.prosrc),pg_get_function_identity_arguments(p.oid)
    from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where p.proname in ('manage_prohouse_invoice','prohouse_invoice_history','prohouse_invoice_pdf',
        'queue_invoice_mail','claim_invoice_mail') and n.nspname in ('private','public');
    select left(regexp_replace(line,'[[:alnum:]._%+-]+@[[:alnum:].-]+','[email]','g'),175)
    from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    cross join lateral regexp_split_to_table(p.prosrc,chr(10)) with ordinality as body(line,pos)
    where n.nspname in ('private','public') and p.proname in
      ('queue_invoice_mail','claim_invoice_mail')
      and line ~* '(invoice_mail|issued_invoices|invoice_terms|old[.]|new[.]|if action|update |insert into|where |for update|return |join |from |deleted_at|order by|limit |begin|select |end if)'
      and line !~* '(password|token|key=|authorization|secret|https?:|@)'
    order by p.proname desc,pos;
    """),flush=True)
