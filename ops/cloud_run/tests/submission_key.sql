-- Optional per-submission key, for the isolated active API only.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

-- An account owns its own key namespace. No diary copy. Retain a tombstone
-- for a removed input to prevent a late retry from bringing the diary back.
create table recovery_model.receipts (
  owner_id uuid not null references auth.users(id) on delete cascade,
  submission_id uuid not null,
  input_id uuid unique references public.emotions(id) on delete set null
    deferrable initially deferred,
  fingerprint text check (fingerprint ~ '^[0-9a-f]{64}$'),
  primary key (owner_id,submission_id),
  check ((input_id is null) = (fingerprint is null))
);
revoke all on recovery_model.receipts from public,anon,authenticated;
grant insert,select on recovery_model.receipts to service_role;
create function recovery_model.clear_fingerprint() returns trigger
language plpgsql security invoker set search_path='' as $$
begin
  new.fingerprint := null;
  return new;
end $$;
create trigger fixture_deleted_input before update of input_id on recovery_model.receipts
  for each row when (new.input_id is null) execute function recovery_model.clear_fingerprint();

create function public.emlis_read_submission(p_user_id uuid,p_submission_id uuid,p_fingerprint text)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
  receipt recovery_model.receipts;
  saved jsonb;
begin
  select * into receipt from recovery_model.receipts where owner_id=p_user_id
    and submission_id=p_submission_id;
  if not found then return null; end if;
  if receipt.input_id is null or receipt.fingerprint is distinct from p_fingerprint then
    return jsonb_build_object('conflict',true);
  end if;
  saved := public.emlis_saved_initial(p_user_id,receipt.input_id);
  if saved is null then return jsonb_build_object('conflict',true); end if;
  return saved || jsonb_build_object('submission_id',p_submission_id);
end $$;

create function public.emlis_submit_once(p_user_id uuid,p_input_id uuid,p_record jsonb,
    p_submission_id uuid,p_fingerprint text)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  saved jsonb;
begin
  if p_submission_id is null or p_input_id is null or p_fingerprint is null then
    raise exception 'Missing submission identity' using errcode='22023';
  end if;
  insert into recovery_model.receipts(owner_id,submission_id,input_id,fingerprint)
    values(p_user_id,p_submission_id,p_input_id,p_fingerprint)
    on conflict (owner_id,submission_id) do nothing;
  if not found then
    return public.emlis_read_submission(p_user_id,p_submission_id,p_fingerprint);
  end if;
  saved := public.emlis_save_with_initial(p_user_id,p_input_id,p_record);
  return saved || jsonb_build_object('submission_id',p_submission_id);
end $$;
revoke all on function public.emlis_read_submission(uuid,uuid,text),
  public.emlis_submit_once(uuid,uuid,jsonb,uuid,text) from public,anon,authenticated;
grant execute on function public.emlis_read_submission(uuid,uuid,text),
  public.emlis_submit_once(uuid,uuid,jsonb,uuid,text) to service_role;
commit;
