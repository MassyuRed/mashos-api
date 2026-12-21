-- Temporarily select this function in the Supabase Custom Access Token hook.
-- Disable the hook at launch. Never change any account or any claim here.
create function public.emlis_private_web_access(event jsonb)
returns jsonb
language sql stable security invoker
set search_path = ''
as $gate$
  select case
    when pg_catalog.jsonb_typeof(event->'claims') = 'object'
      and event->>'user_id' = event->'claims'->>'sub'
      and pg_catalog.encode(pg_catalog.sha256(
        pg_catalog.convert_to(event->>'user_id', 'UTF8')
      ), 'hex') = '7791268981fef6eba9124066880f96029c93322fca466fae796c51d3776c1614'
    then pg_catalog.jsonb_build_object('claims', event->'claims')
    else pg_catalog.jsonb_build_object('error', pg_catalog.jsonb_build_object(
      'http_code', 403, 'message', 'Access is restricted during prelaunch.'))
  end
$gate$;
revoke all on function public.emlis_private_web_access(jsonb) from public, anon, authenticated, service_role;
grant execute on function public.emlis_private_web_access(jsonb) to supabase_auth_admin;
