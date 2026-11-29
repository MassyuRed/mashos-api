-- Keep the existing Piece source and context reads in one network round trip.
-- Never lock or modify rows here. The downstream Piece SQL still owns issuance.
begin;

create function public.piece_emlis_source_read_v2(p_user_id uuid, p_input_id uuid)
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare
  source jsonb := public.emlis_thread_read(p_user_id, p_input_id, null);
  controls jsonb := source #> '{thread,data}';
  result_context jsonb;
begin
  if source is null then
    raise sqlstate 'P0002' using message='emlis_parent_unavailable';
  end if;
  if controls->>'runtime_profile' is distinct from 'q3.plan.sequential.v1'
      or source #> '{thread,source_snapshot}' is distinct from source->'original' then
    return source;
  end if;
  if controls->>'response_profile' = 'natural_reply.v1' then
    -- The archived original-only path can succeed after a plan change without
    -- reading old paid context. Python still checks its complete eligibility.
    if controls->>'evaluated_tier' in ('free', 'plus', 'premium')
        and controls->>'evaluated_tier' is distinct from source->>'tier' then
      return source;
    end if;
    result_context := public.emlis_thread_related_context(p_user_id, p_input_id,
      case when controls ? 'context_guards' then nullif(controls->'context_guards', 'null'::jsonb)
           else '[]'::jsonb end);
  else
    result_context := public.emlis_thread_context(p_user_id, p_input_id);
  end if;
  return source || jsonb_build_object('context', result_context);
end;
$$;

revoke all on function public.piece_emlis_source_read_v2(uuid, uuid) from public, anon, authenticated;
grant execute on function public.piece_emlis_source_read_v2(uuid, uuid) to service_role;

commit;
