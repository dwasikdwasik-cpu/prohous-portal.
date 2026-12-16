-- Disposable Postgres instance only. Sample IDs represent an admin and a client.
create role anon;
create role authenticated;
create schema private;
create schema auth;
grant usage on schema private,auth to authenticated;
create function auth.uid() returns uuid language sql stable as $$
 select nullif(current_setting('app.test_user',true),'')::uuid $$;
create function private.is_finance_admin() returns boolean language sql stable as $$
 select auth.uid()='10000000-0000-4000-8000-000000000001'::uuid $$;
create table public.investments(id uuid primary key,deleted_at timestamptz,client_id uuid);
create function private.has_client_panel(inv uuid, member uuid) returns boolean language sql stable as $$
 select exists(select from public.investments where id=inv and client_id=member) $$;
