"""Two synthetic Free owners in the disposable Emlis thread SQL test database."""
import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx
from test_emlis_q3_application import Q3Database


class PairDatabase(Q3Database):
    def __enter__(self):
        try:
            self.migrate()
            self._install_tier_reads()
            self._rows('alter table public.emotions add column if not exists is_secret boolean not null default false')
            self._rows('alter table public.emotions add column if not exists emotion_strength_avg double precision')
            self.users = tuple(str(uuid4()) for _ in range(2))
            for owner in self.users:
                self._rows('insert into auth.users(id) values ($1)', [owner])
                self._rows("insert into public.profiles(id,subscription_tier) values ($1,'free')", [owner])
        except BaseException:
            self.close()
            raise
        return self

    def _install_tier_reads(self):
        # The rest of the production migration also handles unrelated product tables.
        # Apply its unchanged function bodies to the functions installed in this DB.
        self._rows('create table public.subscription_entitlements(user_id uuid, plan_code text, status text, expires_at timestamptz)')
        self._rows('grant select on public.subscription_entitlements to service_role')
        migration = Path(__file__).resolve().parents[3] / 'supabase/migrations/20261205113000_subscription_effective_tier.sql'
        sql = migration.read_text()
        original = '    original := pg_get_functiondef(target::regprocedure);'
        if sql.count(original) != 1:
            raise RuntimeError('unexpected effective tier migration')
        sql = sql.replace(original, '    if to_regprocedure(target) is null then continue; end if;\n' + original)
        self.proc.stdin.write(json.dumps({'sql':sql,'script':True}) + '\n')
        self.proc.stdin.flush()
        result = json.loads(self.proc.stdout.readline())
        if 'code' in result:
            raise RuntimeError(result)

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)

    def __exit__(self, *exc):
        self.close()

    def _rows(self, sql, params=()):
        result = self.query(sql, params, error_message=True)
        if 'code' in result:
            raise RuntimeError(result)
        return result['rows']

    async def insert_emotion(self, *, user_id, emotions, emotion_details, emotion_strength_avg, memo,
                             memo_action, category, created_at, is_secret, receive_emlis_questions=True):
        if user_id not in self.users:
            raise ValueError('owner is outside this fixture')
        sql = '''insert into public.emotions
            (id,user_id,emotions,emotion_details,emotion_strength_avg,memo,memo_action,category,
             created_at,is_secret,receive_emlis_questions)
            values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
            returning id::text, user_id::text, created_at::text, emotions,emotion_details,
                      emotion_strength_avg,memo,memo_action,category,is_secret,receive_emlis_questions'''
        rows = await asyncio.to_thread(self._rows, sql,
            [str(uuid4()),user_id,emotions,json.dumps(emotion_details, ensure_ascii=False),
             emotion_strength_avg,memo,memo_action,category,created_at,is_secret,receive_emlis_questions])
        return rows[0]

    async def post_emotions(self, path, *, json, **kwargs):
        """Optional boundary for api_emotion_submit._sb_post_shared, retaining the regular insert adapter."""
        if path != '/rest/v1/emotions':
            raise AssertionError('unexpected database endpoint')
        data = dict(json)
        for field in ('memo_action','emotion_details','emotion_strength_avg','category'):
            data.setdefault(field, None)
        return httpx.Response(201, json=[await self.insert_emotion(**data)])

    def counts(self):
        return self._rows('''select u.id::text as user_id,
            (select count(*)::int from public.emotions e where e.user_id=u.id) as inputs,
            (select count(*)::int from public.emlis_input_threads t where t.user_id=u.id) as threads,
            (select count(*)::int from public.emlis_thread_events e join public.emlis_input_threads t
             on t.id=e.thread_id where t.user_id=u.id and e.kind='OBSERVATION') as observations
            from auth.users u order by u.id''')
