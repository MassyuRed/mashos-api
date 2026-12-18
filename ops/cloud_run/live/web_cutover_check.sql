-- Single snapshot after a separately confirmed empty initial/submissions baseline.
-- Run with full read visibility. Counts and flags only. Neither the client device,
-- the cloud region nor successful on-screen rendering can be inferred here.
with baseline as (
    select (select count(*) from emlis_delivery.initial) as initial_rows,
           (select count(*) from emlis_delivery.submissions) as submissions,
           (row_security_active('emlis_delivery.initial'::regclass)
            or row_security_active('emlis_delivery.submissions'::regclass)
            or row_security_active('public.emotions'::regclass)
            or row_security_active('public.emlis_input_threads'::regclass)
            or row_security_active('public.emlis_thread_events'::regclass)
            or row_security_active('public.piece_records'::regclass)) as rls_filtered
), candidate as (
    select i.input_id,i.owner_id,i.state='done' and i.claims>0 and i.token is null
           and i.expires_at is null and i.worker_id is not null and i.request_id is not null as worker_done
      from baseline b cross join emlis_delivery.initial i
      join emlis_delivery.submissions s using (input_id,owner_id)
     where b.initial_rows=1 and b.submissions=1 and not b.rls_filtered and i.fingerprint is not null
), diary as (
    select c.*,
           e.is_secret is false and e.created_at is not null
           and array_ndims(e.emotions)=1 and cardinality(e.emotions) between 1 and 5
           and cardinality(e.emotions)=d.total and d.total=d.matched as graph_ready
      from candidate c join public.emotions e on e.id=c.input_id and e.user_id=c.owner_id
      cross join lateral (
          select count(*) as total, count(distinct item->>'type') filter (
              where item->>'type' in ('喜び','怒り','悲しみ','平穏','不安')
                and item->>'type'=any(e.emotions) and item->>'strength' in ('weak','medium','strong')
          ) as matched
          from jsonb_array_elements(case when jsonb_typeof(e.emotion_details)='array'
                                         then e.emotion_details else '[]'::jsonb end) item
      ) d
), replies as (
    select d.input_id
      from diary d join public.emlis_input_threads t
        on t.original_emotion_id=d.input_id and t.user_id=d.owner_id
      join public.emlis_thread_events v on v.thread_id=t.id and v.id=t.last_observation_event_id
     where t.state='COMPLETED' and t.active_attempt_id is null and v.kind='OBSERVATION'
       and jsonb_typeof(v.payload->'text')='string' and v.payload->>'text' ~ '[^[:space:]]'
), pieces as (
    select p.owner_user_id=d.owner_id and p.visibility_scope='private'
           and p.piece_text ~ '[^[:space:]]'
           and ((p.lifecycle_status='preview_draft' and p.expires_at>statement_timestamp())
                or (p.lifecycle_status='saved' and p.saved_at is not null and p.expires_at is null)) as valid
      from diary d join public.piece_records p on p.source_input_id=d.input_id::text
), checks as (
    select b.*, (select count(*) from diary where worker_done) as processed,
           (select count(*) from diary where graph_ready) as graph_inputs,
           (select count(*) from replies) as completed_replies,
           (select count(*) from pieces) as linked_pieces,
           (select count(*) from pieces where valid) as private_pieces
      from baseline b
)
select *, not rls_filtered and initial_rows=1 and submissions=1 and processed=1
       and graph_inputs=1 and completed_replies=1 and linked_pieces=1 and private_pieces=1 as verified
  from checks;
