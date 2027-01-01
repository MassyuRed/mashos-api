"""A successful check of two unrelated bare replies must expire with the original evidence."""
import asyncio
from uuid import UUID
import pytest
import analysis_cumulative_service as service
from test_analysis_cumulative import OWNER
from test_analysis_initial_reply_plan import _model
from test_analysis_original_history import choice_sql_source, sql_script, sql_source  # noqa: F401
from test_analysis_recorded_reply_update import _seed, stage_resume_storage
from test_analysis_reply_anchors import prepared, reader, _synthetic_provider_consent


A = '町田さんに昼食の配達を頼まれた。私は引き受けた。'
B = '田辺さんに会議の記録を頼まれた。私は断った。'


@pytest.mark.parametrize('a,b,expected', [
    (A, B, True), (A, B.replace('田辺', '町田'), True),
    (A.replace('私は', '私は朝から'), B, True),
    (A, A.replace('引き受けた', '断った'), False),
    (A, B.replace('会議の記録', '昼食の配達'), False),
    (A, B.replace('私は', '弟は'), False),
    (A, B.replace('私は', '私は多忙なので'), False),
    (A, B+'仕事があるためだ。', False),
    (A, B+'あとで撤回した。', False),
    (A, B+'雨が降った。', False),
    (A, B.replace('断った', '断ったと思う'), False),
])
def test_require_a_positive_match_of_both_complete_sources(a,b,expected):
    assert reader.unexplained_pair(prepared(a,b)) == expected
    assert not reader.unexplained_pair(prepared(a,b,'次は仕事を休んで引き受けた。'))


def test_shortfall_read_guard_on_real_snapshot(choice_sql_source, monkeypatch):
    db = choice_sql_source
    sql = _seed(db, monkeypatch)
    stage_resume_storage(db)
    sql("create schema if not exists emlis_health_consent")
    sql("""create or replace function emlis_health_consent.receipt_matches(uuid,text,integer)
           returns boolean language sql stable as $$select $2='test' and $3=4$$""")
    sql('grant usage on schema emlis_health_consent to service_role')
    sql("""alter table public.astor_jobs add column health_consent_version text,
           add column health_consent_revision integer""")
    sql('grant select on public.astor_jobs to service_role')
    sql_script(db, '20270101175000_analysis_map_shortfall_current.sql')
    sql_script(db, '20270101182600_analysis_confirm_withdrawn_replies.sql')
    for role in ['anon','authenticated','service_role']:
        grant = sql("select has_function_privilege($1::name, 'public.analysis_map_shortfall_current(uuid)','execute') as allowed",role)
        assert grant[0]['allowed'] == (role == 'service_role')
    def save(i, text):
        sql("insert into public.emotions values ($1,$2,$3,$4,'',array['生活'],array['平穏'],'[]')",
            str(UUID(int=i)), OWNER, f'2026-11-{i:02d}T01:00:00',text)
    save(11,A)
    save(12,B)
    sql("update public.profiles set subscription_tier='plus'")

    async def check():
        def current(uid=OWNER):
            return service._rpc('analysis_map_shortfall_current',dict(p_user_id=uid))
        calls = []
        first = await service.ensure_map(OWNER, paid_only=True, model_source=_model(calls,503))
        assert not calls and not first.get('refresh_status') and not first['report_id']
        assert first['skip_reason'] == service.INSUFFICIENT_MAP_INPUT and first['reason'] == 'insufficient_input'
        assert not await current()
        sql("""insert into public.astor_jobs (job_key,job_type,user_id,payload,status,finished_at,
             health_consent_version,health_consent_revision) values
             ('myprofile_latest_refresh:'||$1::uuid::text,'myprofile_latest_refresh_v1',$1::uuid,
             jsonb_build_object('analysis_shortfall_v1',$2::text),'done',now(),'test',4)""",
             OWNER,first['_shortfall_guard'])
        assert await current() and not await current(str(UUID(int=502)))
        for change in ("status='queued'", "last_error='bad'", "health_consent_revision=5",
                       "job_type='different'", "payload='{}'", "finished_at=null"):
            sql('update public.astor_jobs set '+change)
            assert not await current()
            sql("""update public.astor_jobs set status='done',last_error=null,health_consent_revision=4,
                   job_type='myprofile_latest_refresh_v1',finished_at=now(),
                   payload=jsonb_build_object('analysis_shortfall_v1',$1::text)""",first['_shortfall_guard'])
        sql("update public.profiles set subscription_tier='free'")
        assert not await current()
        sql("update public.profiles set subscription_tier='premium'")
        assert await current()
        sql("update public.emotions set memo=$1 where id=$2", B+'仕事のためだ。',str(UUID(int=12)))
        assert not await current()
        sql('update public.emotions set memo=$1 where id=$2',B,str(UUID(int=12)))
        assert await current()
        save(13,'別の日に資料を受け取った。')
        assert not await current()
        async def confirm_latest_guard():
            snap = await service._rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER))
            sql("update public.astor_jobs set payload=jsonb_build_object('analysis_shortfall_v1',$1::text)", snap['guard'])

        await confirm_latest_guard()
        assert await current()
        for index in range(14, 20):
            save(index, '駅で新聞を買った。')
            assert not await current()
            await confirm_latest_guard()
            assert (await current()) is (index <= 18)
        # No change to the input. A completed job with the same exact
        # receipt can now acknowledge a withdrawal beyond record eight.
        sql_script(db, '20270101185500_analysis_shortfall_long_history.sql')
        assert await current()
        sql("update public.astor_jobs set health_consent_revision=3")
        assert not await current()
        sql("update public.astor_jobs set health_consent_revision=4")
        assert await current()
        sql("delete from public.emotions where id=$1",str(UUID(int=12)))
        assert not await current()
    with _synthetic_provider_consent(OWNER, monkeypatch):
        asyncio.run(check())
