-- Isolated fixture, after submission_key.sql. Preserve every undated legacy row.
begin;
do $$
begin
  if to_regclass('pg_temp.offline_recovery_fixture') is null then
    raise exception 'Requires the disposable recovery test fixture';
  end if;
end $$;

alter table recovery_model.receipts add column expires_at timestamptz;
create index receipt_expiry on recovery_model.receipts(expires_at) where expires_at is not null;
alter table recovery_model.receipts enable row level security;
revoke all on recovery_model.receipts from public,anon,authenticated,service_role;
grant select,insert on recovery_model.receipts to service_role;

-- A single non-identifying watermark. Even a clock correction cannot make
-- keys whose receipts have been purged eligible to create a new input.
create table recovery_model.receipt_retention_clock (
  singleton boolean primary key default true check (singleton),
  retired_through timestamptz not null
);
insert into recovery_model.receipt_retention_clock(retired_through) values ('-infinity');
alter table recovery_model.receipt_retention_clock enable row level security;
revoke all on recovery_model.receipt_retention_clock from public,anon,authenticated,service_role;
grant select on recovery_model.receipt_retention_clock to service_role;

create or replace function public.emlis_read_submission(p_user_id uuid,p_submission_id uuid,p_fingerprint text)
returns jsonb language plpgsql stable security invoker set search_path='' as $$
declare
  receipt recovery_model.receipts;
  issued timestamptz;
  fence timestamptz;
  saved jsonb;
begin
  select * into receipt from recovery_model.receipts where owner_id=p_user_id and submission_id=p_submission_id;
  -- V7 timestamps are Unix milliseconds, independent of the diary's editable timestamp.
  -- Undated rows keep their original replay and deletion semantics.
  if substring(p_submission_id::text,15,1)='7'
        and (receipt.owner_id is null or receipt.expires_at is not null) then
    issued := timestamptz 'epoch' + (('x'||left(replace(p_submission_id::text,'-',''),12))::bit(48)::bigint
                                    * interval '1 millisecond');
    select retired_through into fence from recovery_model.receipt_retention_clock where singleton;
    if fence is null or issued>clock_timestamp()+interval '5 minutes'
       or issued+interval '48 hours'<=greatest(clock_timestamp(),fence)
       or (receipt.owner_id is not null and receipt.expires_at is distinct from issued+interval '48 hours')
    then return jsonb_build_object('conflict',true); end if;
  end if;
  if receipt.owner_id is null then return null; end if;
  if receipt.input_id is null or receipt.fingerprint is distinct from p_fingerprint then
    return jsonb_build_object('conflict',true);
  end if;
  saved := public.emlis_saved_initial(p_user_id,receipt.input_id);
  if saved is null then return jsonb_build_object('conflict',true); end if;
  return saved || jsonb_build_object('submission_id',p_submission_id);
end $$;

create or replace function public.emlis_submit_once(p_user_id uuid,p_input_id uuid,p_record jsonb,
    p_submission_id uuid,p_fingerprint text)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare
  saved jsonb;
  deadline timestamptz;
  fence timestamptz;
begin
  if p_submission_id is null or p_input_id is null or p_user_id is null or p_fingerprint is null
     or substring(p_submission_id::text,15,1) not in ('4','7')
     or substring(p_submission_id::text,20,1) not in ('8','9','a','b') then
    raise exception 'Invalid submission identity' using errcode='22023';
  end if;
  saved := public.emlis_read_submission(p_user_id,p_submission_id,p_fingerprint);
  if saved is not null then return saved; end if;
  if substring(p_submission_id::text,15,1)='7' then
    deadline := timestamptz 'epoch' + (('x'||left(replace(p_submission_id::text,'-',''),12))::bit(48)::bigint
                                      * interval '1 millisecond') + interval '48 hours';
  end if;
  insert into recovery_model.receipts(owner_id,submission_id,input_id,fingerprint,expires_at)
    values(p_user_id,p_submission_id,p_input_id,p_fingerprint,deadline)
    on conflict (owner_id,submission_id) do nothing;
  if not found then
    return public.emlis_read_submission(p_user_id,p_submission_id,p_fingerprint);
  end if;
  -- A competing insert or maintenance transaction may have blocked this claim.
  -- Roll back the reservation too if its acceptance window closed in the meantime.
  if deadline is not null then
    select retired_through into fence from recovery_model.receipt_retention_clock where singleton;
    if fence is null or deadline<=greatest(clock_timestamp(),fence) then
      raise exception 'Submission expired' using errcode='P9951';
    end if;
  end if;
  saved := public.emlis_save_with_initial(p_user_id,p_input_id,p_record);
  return saved || jsonb_build_object('submission_id',p_submission_id);
exception when sqlstate 'P9951' then
  return jsonb_build_object('conflict',true);
end $$;
-- CREATE OR REPLACE keeps the existing ACL, including a suspended writer on rollback.
revoke all on function public.emlis_read_submission(uuid,uuid,text),
    public.emlis_submit_once(uuid,uuid,jsonb,uuid,text) from public,anon,authenticated;
commit;
