-- Service-only compare-and-clear following an explicit FCM UNREGISTERED.
-- The request never places a registration token in a URL. No preference or
-- Web Push subscription is changed. Later registrations take precedence.
create function public.emlis_retire_unregistered_fcm(p_owner uuid, p_digest text)
returns boolean
language sql volatile security invoker
set search_path = ''
as $$
  with retired as (
    update public.profiles
       set push_token = null, push_deep_insight_token_sha256 = null
     where id = p_owner
       and push_token is not null and btrim(push_token) <> ''
       and encode(sha256(convert_to(push_token, 'UTF8')), 'hex') = p_digest
     returning 1
  )
  select exists(select 1 from retired);
$$;
revoke all on function public.emlis_retire_unregistered_fcm(uuid, text) from public, anon, authenticated;
grant execute on function public.emlis_retire_unregistered_fcm(uuid, text) to service_role;
notify pgrst, 'reload schema';
