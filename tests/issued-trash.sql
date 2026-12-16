insert into investments(id,client_id) values
 ('20000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000002'),
 ('20000000-0000-4000-8000-000000000002',null);
set plpgsql.check_asserts=on;
set role authenticated;
do $test$
declare
 admin_id uuid:='10000000-0000-4000-8000-000000000001';
 client_id uuid:='10000000-0000-4000-8000-000000000002';
 inv uuid:='20000000-0000-4000-8000-000000000001';
 other_inv uuid:='20000000-0000-4000-8000-000000000002';
 doc uuid:=gen_random_uuid(); second uuid:=gen_random_uuid(); term uuid:=gen_random_uuid();
 pdf text:=encode(convert_to('%PDF-1.6 test','UTF8'),'base64');
 details jsonb:=jsonb_build_object('number','TEST 123','issued_on','2026-12-16','total_cents',25000,'pdf',pdf,
 'terms',jsonb_build_array(jsonb_build_object('id',term,'due_on','2026-12-20','cents',15000),
 jsonb_build_object('id',gen_random_uuid(),'due_on','2026-12-30','cents',10000)));
 original jsonb; current_row jsonb;
begin
 perform set_config('app.test_user',admin_id::text,true);
 perform public.manage_prohouse_invoice(inv,doc,0,'save',details);
 perform public.manage_prohouse_invoice(inv,doc,1,'paid',jsonb_build_object('term',term));
 original:=public.prohouse_invoice_history(inv)->0;
 assert original->'terms'->0->>'paid_at' is not null;
 begin
  perform public.move_prohouse_invoice(inv,doc,1,'trash');
  raise exception using errcode='XX000',message='stale revision accepted';
 exception when sqlstate 'P0001' then null;end;
 begin
  perform public.move_prohouse_invoice(other_inv,doc,2,'trash');
  raise exception using errcode='XX000',message='wrong project accepted';
 exception when sqlstate 'P0001' then null;end;
 perform set_config('app.test_user',client_id::text,true);
 begin
  perform public.move_prohouse_invoice(inv,doc,2,'trash');
  raise exception 'client deletion';
 exception when insufficient_privilege then null;end;
 perform set_config('app.test_user',admin_id::text,true);
 perform public.move_prohouse_invoice(inv,doc,2,'trash');
 assert public.prohouse_invoice_history(inv)='[]'::jsonb;
 assert public.prohouse_invoice_history(inv,client_id)='[]'::jsonb;
 assert public.prohouse_invoice_pdf(inv,doc,client_id) is null;
 assert public.prohouse_issued_trash(inv)->0->>'id'=doc::text;
 assert public.prohouse_issued_trash(inv)->0->>'revision'='3';
 assert public.prohouse_issued_trash(other_inv)='[]'::jsonb;
 begin
  perform public.manage_prohouse_invoice(inv,doc,3,'unpaid',jsonb_build_object('term',term));
  raise exception using errcode='XX000',message='paid term changed in trash';
 exception when sqlstate 'P0001' then null;end;
 begin
  perform public.move_prohouse_invoice(inv,doc,3,'trash');
  raise exception using errcode='XX000',message='repeated deletion';
 exception when sqlstate 'P0001' then null;end;
 perform set_config('app.test_user',client_id::text,true);
 assert public.prohouse_invoice_history(inv)='[]'::jsonb;
 assert public.prohouse_invoice_pdf(inv,doc) is null;
 begin
  perform public.prohouse_issued_trash(inv);
  raise exception 'client trash access';
 exception when insufficient_privilege then null;end;
 begin
  perform public.move_prohouse_invoice(inv,doc,3,'restore');
  raise exception 'client restore';
 exception when insufficient_privilege then null;end;
 perform set_config('app.test_user',admin_id::text,true);
 perform public.manage_prohouse_invoice(inv,second,0,'save',details);
 begin
  perform public.move_prohouse_invoice(inv,doc,3,'restore');
  raise exception 'duplicate accepted';
 exception when unique_violation then null;end;
 perform public.move_prohouse_invoice(inv,second,1,'trash');
 assert public.claim_invoice_mail()=0;
 perform public.move_prohouse_invoice(inv,doc,3,'restore');
 perform set_config('app.test_user',client_id::text,true);
 current_row:=public.prohouse_invoice_history(inv)->0;
 assert current_row->>'revision'='4';
 assert current_row-'revision'=original-'revision';
 assert public.prohouse_invoice_pdf(inv,doc)=pdf;
 assert not has_function_privilege('anon','public.prohouse_issued_trash(uuid)','EXECUTE');
 assert not has_function_privilege('anon','public.move_prohouse_invoice(uuid,uuid,integer,text)','EXECUTE');
end $test$;
reset role;
do $$begin assert public.claim_invoice_mail()=2;end$$;
select 'TRASH_SQL_TESTS_OK';
