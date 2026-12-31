"""Saved answer availability uses the existing history RPC and an isolated PostgreSQL database."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_emlis_q3_application import qdb as qdb

MIGRATION = "20261231093000_emlis_saved_reply_access.sql"


def install_saved_reply_access(db):
    """The Q3 fixture predates visibility and EIUS. Install their real checks first."""
    ready = db.query("""select to_regprocedure('public.emlis_eius_current(uuid,uuid,text)') is not null as eius,
        strpos(pg_get_functiondef('public.emlis_thread_history_read(uuid,uuid)'::regprocedure),
               'saved_reply_access') > 0 as saved""")["rows"][0]
    if not ready["eius"]:
        from test_eius_observation import install_eius
        install_eius(db)
    if not ready["saved"]:
        sql = (Path(__file__).parents[2] / "supabase/migrations" / MIGRATION).read_text()
        db.proc.stdin.write(json.dumps(dict(sql=sql, script=True)) + "\n")
        db.proc.stdin.flush()
        result = json.loads(db.proc.stdout.readline())
        assert "code" not in result, result


@pytest.fixture(scope="module", autouse=True)
def access_migration(qdb):
    install_saved_reply_access(qdb)


def _query(db, sql, *values, role=None):
    result = db.query(sql, list(values), role, error_message=True)
    assert 'code' not in result, result
    return result['rows']


def _read(db, owner, entry, *, role='service_role'):
    return _query(db, 'select public.emlis_thread_history_read($1,$2) as saved',
                  owner, entry, role=role)[0]['saved']


def _plan(db, owner, plan):
    _query(db, 'update public.profiles set subscription_tier=$2 where id=$1', owner, plan)


def _case(db, prior, current, count, *, age=0):
    owner, entry = str(uuid4()), str(uuid4())
    _query(db, 'insert into auth.users values ($1)', owner)
    _query(db, 'insert into public.profiles(id,subscription_tier) values ($1,$2)', owner, current)
    refs = [_input(db, owner, age + i + 1) for i in range(count)]
    _input(db, owner, age, entry)
    thread, observation = _save(db, owner, entry, prior, refs)
    return owner, entry, thread, observation, refs


def _input(db, owner, age, entry=None):
    entry = entry or str(uuid4())
    _query(db, """insert into public.emotions(id,user_id,created_at,memo)
        values ($1,$2,(now() - $3::int*interval '1 day') at time zone 'UTC','synthetic')""",
           entry, owner, age)
    return entry


def _save(db, owner, entry, tier, refs):
    thread, observation = str(uuid4()), str(uuid4())
    _query(db, """insert into public.emlis_input_threads(id,user_id,original_emotion_id,
        revision,state,issued_count,source_prefix_ref,source_snapshot,data)
        select $1,$2,e.id,2,'COMPLETED',0,'synthetic',public.emlis_parent_source(e),
          jsonb_build_object('runtime_profile','q3.plan.sequential.v1','response_profile','natural_reply.v1',
            'evaluated_tier',$3::text,'started_tier',$3::text,'body_state','FINAL',
            'context_guards',(select coalesce(jsonb_agg(jsonb_build_array(h.id,
              md5(public.emlis_parent_source(h)::text),coalesce(ht.revision,0)) order by h.created_at),'[]'::jsonb)
              from public.emotions h left join public.emlis_input_threads ht on ht.original_emotion_id=h.id
              where h.id=any($5::uuid[])),'context_feedback','[]'::jsonb,'frame_target_dependencies','[]'::jsonb)
        from public.emotions e where e.id=$4""", thread, owner, tier, entry, refs)
    _query(db, """insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,payload)
        select $1,t.id,1,'OBSERVATION',0,jsonb_build_object('text','saved','stage','INITIAL',
          'context_ref','synthetic','source_prefix_ref',t.source_prefix_ref,
          'context_guards',t.data->'context_guards') from public.emlis_input_threads t where t.id=$2""",
           observation, thread)
    _query(db, 'update public.emlis_input_threads set last_observation_event_id=$2 where id=$1', thread, observation)
    return thread, observation


@pytest.mark.parametrize('prior,current,count', [
    ('plus','free',3), ('premium','plus',6), ('premium','free',6),
    ('free','plus',0), ('free','premium',0), ('plus','premium',3),
])
def test_saved_access_only_adds_validation_to_history(qdb, prior, current, count):
    owner, entry, thread, observation, refs = _case(qdb, prior, current, count)
    value = _read(qdb, owner, entry)
    assert value['saved_reply_access'] == {'tier': prior, 'valid': True}
    assert value['tier'] == current and value['thread']['id'] == thread
    assert len(value['context']['history']) == min(count, {'free': 0,'plus': 3,'premium': 6}[current])
    write_read = _query(qdb,'select public.emlis_thread_read($1,$2,null) as v',owner,entry,
                        role='service_role')[0]['v']
    assert 'saved_reply_access' not in write_read and write_read['tier'] == current
    _query(qdb,'update public.emotions set is_secret=true where id=$1',entry)
    assert _read(qdb, owner, entry)['saved_reply_access']['valid']
    _plan(qdb,owner,prior)
    assert 'saved_reply_access' not in _read(qdb, owner, entry)


@pytest.mark.parametrize('change', ['edit', 'secret', 'delete', 'revision', 'foreign', 'original', 'too_many'])
def test_stale_guard_cannot_restore_deleted_or_changed_content(qdb,change):
    owner, entry, thread, observation, refs = _case(qdb,'plus','free',4 if change=='too_many' else 1)
    if change == 'revision':
        _save(qdb, owner, refs[0], 'free', [])
    elif change == 'foreign':
        stranger = str(uuid4())
        _query(qdb,'insert into auth.users values ($1)',stranger)
        _query(qdb,'update public.emotions set user_id=$2 where id=$1',refs[0],stranger)
    elif change == 'secret':
        _query(qdb,'update public.emotions set is_secret=true where id=$1',refs[0])
    elif change == 'delete':
        _query(qdb,'delete from public.emotions where id=$1',refs[0])
    elif change in ('edit','original'):
        _query(qdb,"update public.emotions set memo='changed' where id=$1",entry if change=='original' else refs[0])
    assert _read(qdb,owner,entry)['saved_reply_access']=={'tier':'plus','valid':False}


def test_only_service_can_check_saved_replies_and_only_for_owner(qdb):
    owner, entry, thread, observation, _ = _case(qdb,'plus','free',0)
    stranger = str(uuid4())
    assert _read(qdb,stranger,entry) is None
    valid = 'select public.emlis_saved_reply_valid($1,$2,$3,2) as valid'
    assert not _query(qdb,valid,stranger,entry,observation,role='service_role')[0]['valid']
    for role in ('anon','authenticated'):
        assert qdb.query(valid, [owner,entry,observation],role)['code']=='42501'
        assert qdb.query('select public.emlis_thread_history_read($1,$2)',[owner,entry],role)['code']=='42501'
    assert qdb.query('select id from public.emlis_interpretation_updates',[], 'service_role')['code']=='42501'
    _query(qdb,"update public.emlis_input_threads set state='AWAITING_ANSWER' where id=$1",thread)
    assert 'saved_reply_access' not in _read(qdb,owner,entry)
    _query(qdb,'delete from public.emotions where id=$1',entry)
    assert _read(qdb,owner,entry) is None


@pytest.mark.parametrize('change', ['edit', 'hidden', 'delete', 'version', 'event', 'extra'])
def test_cross_thread_frame_tracks_only_the_saved_owner_and_versions(qdb, change):
    owner, entry, thread, observation, refs = _case(qdb, 'premium', 'free', 1)
    target = _input(qdb,owner,2)
    other, _ = _save(qdb,owner,target,'premium',[])
    event = str(uuid4())
    _query(qdb, """insert into public.emlis_frame_feedback(user_id,source_emotion_id,
        frame_key,frame_ref,status,version) values($1,$2,'frame','ref','CONFIRMED',2)""",owner,refs[0])
    _query(qdb, """insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,payload)
        values ($1,$2,2,'OPERATION',0,jsonb_build_object('status','FRAME_CONFIRMED',
          'frame_feedback_target',jsonb_build_object('frame_key','frame','frame_ref','ref',
            'input_id',$3::text,'feedback_version',2)))""",event,other,refs[0])
    _query(qdb, """update public.emlis_input_threads t set data=t.data ||
        jsonb_build_object('context_feedback',jsonb_build_array(jsonb_build_array('frame',2)),
          'frame_target_dependencies',jsonb_build_array(jsonb_build_array('frame',2,e.id,
            md5(public.emlis_parent_source(e)::text),v.id,md5(v.payload::text))))
        from public.emotions e, public.emlis_thread_events v
        where t.id=$1 and e.id=$2 and v.id=$3""",thread,target,event)
    value = _read(qdb,owner,entry)
    assert value['saved_reply_access'] == {'tier':'premium','valid':True}
    assert not value['context']['feedback'] and not value['context']['frame_target_dependencies']
    if change == 'version':
        _query(qdb,'update public.emlis_frame_feedback set version=3 where user_id=$1',owner)
    elif change == 'extra':
        _query(qdb,"""insert into public.emlis_frame_feedback(user_id,source_emotion_id,
            frame_key,frame_ref,status) values($1,$2,'other','different','CONFIRMED')""",owner,entry)
    elif change == 'event':
        _query(qdb,"""update public.emlis_thread_events set payload=payload || '{"different":true}'
            where id=$1""",event)
    elif change == 'edit':
        _query(qdb, "update public.emotions set memo='changed' where id=$1",target)
    elif change == 'delete':
        _query(qdb, 'delete from public.emotions where id=$1',target)
    else:
        _query(qdb,'update public.emotions set is_secret=true where id=$1',target)
    assert not _read(qdb,owner,entry)['saved_reply_access']['valid']


def _link_note(qdb, owner, thread, obs, *, age=1, tier='plus'):
    past = _input(qdb, owner, age)
    prior, target = _save(qdb,owner,past,tier,[])
    note = str(uuid4())
    _query(qdb, """insert into public.emlis_interpretation_updates(id,user_id,thread_id,target_event_id,
        source_revision,request_key,state,target_text,explanation,reply_text)
        values ($1,$2,$3,$4,2,'example','ready','saved','synthetic note','synthetic response')""",
           note,owner,prior,target)
    _query(qdb, """update public.emlis_input_threads t set data=t.data ||
        jsonb_build_object('context_guards',jsonb_build_array(jsonb_build_array(h.id,
            md5(public.emlis_parent_source(h)::text),2))) from public.emotions h
        where t.id=$1 and h.id=$2""",thread,past)
    _query(qdb, """update public.emlis_thread_events v set payload=v.payload ||
        jsonb_build_object('context_guards',t.data->'context_guards',
          'eius_guards',jsonb_build_array(jsonb_build_array($2::uuid,1)))
        from public.emlis_input_threads t where v.thread_id=t.id and v.id=$1""",obs,note)
    return past, prior, target, note


@pytest.mark.parametrize('change', ['revision','disable','delete','dispute','hidden','indirect'])
def test_eius_validation_never_releases_the_prior_paid_explanation(qdb,change):
    owner, entry, thread, obs, _ = _case(qdb,'premium','free',0)
    past, prior, target, note = _link_note(qdb,owner,thread,obs)
    value = _read(qdb,owner,entry)
    assert value['saved_reply_access'] == {'tier':'premium','valid':True}
    assert not value['context']['history'] and 'synthetic note' not in json.dumps(value)
    if change == 'disable':
        _query(qdb,'update public.emlis_interpretation_updates set reuse=false where id=$1',note)
    elif change == 'revision':
        _query(qdb,'update public.emlis_interpretation_updates set revision=2 where id=$1',note)
    elif change == 'delete':
        _query(qdb,'delete from public.emlis_interpretation_updates where id=$1',note)
    elif change == 'dispute':
        _query(qdb, """insert into public.emlis_interpretation_updates(user_id,thread_id,target_event_id,
            source_revision,request_key,state,target_text,explanation)
            values ($1,$2,$3,2,'dispute','needs_detail','saved','synthetic dispute')""",owner,prior,target)
    elif change == 'indirect':
        _query(qdb, """update public.emlis_thread_events set payload=payload ||
            jsonb_build_object('eius_guards',jsonb_build_array(jsonb_build_array($2::uuid,1)))
            where id=$1""",target,str(uuid4()))
    else:
        _query(qdb,'update public.emotions set is_secret=true where id=$1',past)
    assert not _read(qdb,owner,entry)['saved_reply_access']['valid']


@pytest.mark.parametrize("current", ["free", "plus", "premium"])
def test_old_plus_eius_reopens_without_extending_generation_or_granting_new_material(qdb, current):
    owner, entry, thread, obs, _ = _case(qdb, "plus", current, 0, age=400)
    _, prior, target, note = _link_note(qdb, owner, thread, obs, age=401)
    _link_note(qdb, owner, prior, target, age=402)
    expected = {"tier": "plus", "valid": True}
    assert _read(qdb, owner, entry)["saved_reply_access"] == expected
    _plan(qdb, owner, "free")
    assert _read(qdb, owner, entry)["saved_reply_access"] == expected
    _plan(qdb, owner, "plus")
    assert _read(qdb, owner, entry)["saved_reply_access"] == expected
    assert not _query(qdb, "select public.emlis_eius_current($1,$2,'plus') as valid",
                      owner, note)[0]["valid"]
    assert _query(qdb, "select public.emlis_thread_read($1,$2,null) as v", owner, entry,
                  role="service_role")[0]["v"] is None


@pytest.mark.parametrize("change", ["premium", "map", "private", "edited", "deleted", "revision", "reuse"])
def test_old_plus_nested_dependencies_still_enforce_the_saved_access_scope(qdb, change):
    owner, entry, thread, obs, _ = _case(qdb, "plus", "plus", 0, age=400)
    _, parent, target, _ = _link_note(qdb, owner, thread, obs, age=402)
    ref, inner, event, note = _link_note(qdb, owner, parent, target, age=403)
    assert _read(qdb, owner, entry)["saved_reply_access"]["valid"]
    if change == "premium":
        _query(qdb, """update public.emlis_input_threads set data=data ||
            '{"evaluated_tier":"premium"}' where id=$1""", inner)
    elif change == "map":
        _query(qdb, """update public.emlis_thread_events set payload=payload ||
            '{"watashi_map_reception":{}}' where id=$1""", event)
    elif change == "private":
        _query(qdb, "update public.emotions set is_secret=true where id=$1", ref)
    elif change == "edited":
        _query(qdb, "update public.emotions set memo='changed' where id=$1", ref)
    elif change == "deleted":
        _query(qdb, "delete from public.emotions where id=$1", ref)
    elif change == "revision":
        _query(qdb, "update public.emlis_interpretation_updates set revision=2 where id=$1", note)
    else:
        _query(qdb, "update public.emlis_interpretation_updates set reuse=false where id=$1", note)
    for plan in ("plus", "premium", "free"):
        _plan(qdb, owner, plan)
        assert _read(qdb, owner, entry)["saved_reply_access"] == {"tier": "plus", "valid": False}
