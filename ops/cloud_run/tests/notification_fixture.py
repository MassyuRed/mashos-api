"""Only the disposable notification dependencies, extracted from 840c2559."""
from hashlib import sha1
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[3] / "supabase/migrations"


def _read(name, blob):
    raw = (MIGRATIONS / name).read_bytes()
    if sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() != blob:
        raise ValueError(f"Review changed notification migration {name}")
    return raw.decode()


def _section(text, start, end):
    position = text.index(start)
    return text[position:text.index(end, position)]


def existing_notifications_sql():
    # The settings bridge, directed links and minimal profiles are test doubles.
    # Actual visibility, moderation, Web Push fanout and conflict logic are pinned.
    visibility = _read("20261121111000_follow_author_content_visibility.sql",
                       "6988403ccbccd8d0f5dc4634a8daead90b5f2289")
    moderation = _read("20261202083058_content_moderation.sql", "3ecdd08a062fdef81178343b2b070272474ba13a")
    receive = _read("20261206012125_follow_piece_receive_preferences.sql",
                    "0011be16ea412a861bd84da71481b24cfc3a5fec")
    web = _read("20261210133000_emlis_web_push.sql", "2abb6cf6684d719b43cbf0148f57a51a779ff68b")
    return "\n".join([
        """
        begin;
        do $$ begin
          if to_regclass('pg_temp.offline_recovery_fixture') is null then
            raise exception 'Disposable notification fixture required';
          end if;
        end $$;
        alter table public.profiles add column display_name text, add column push_enabled boolean;
        create table public.friend_emotion_feed(
            id bigint generated always as identity primary key,
            viewer_user_id uuid not null references auth.users(id),
            owner_user_id uuid not null references auth.users(id), owner_name text not null,
            items jsonb not null, created_at timestamptz not null default now(), web_push_read_at timestamptz);
        alter table public.friend_emotion_feed enable row level security;
        grant select,insert,update,delete on public.friend_emotion_feed to service_role;
        create table public.myprofile_links(viewer_user_id uuid,owner_user_id uuid,
            primary key(viewer_user_id,owner_user_id));
        create table public.friend_notification_settings(viewer_user_id uuid,owner_user_id uuid,
            is_enabled boolean not null,primary key(viewer_user_id,owner_user_id));
        create view public.emotion_notification_settings as
            select viewer_user_id,owner_user_id,is_enabled from public.friend_notification_settings;
        grant select on public.emotion_notification_settings,public.myprofile_links to service_role;
        """,
        _section(visibility, "CREATE TABLE public.follow_author_visibility_overrides", "CREATE VIEW public."),
        _section(moderation, "CREATE TABLE public.user_blocks", "CREATE TABLE public.content_reports"),
        _section(moderation, "CREATE SCHEMA moderation_internal", "CREATE TRIGGER moderation_keep_blocks_on_follow_requests"),
        _section(moderation, "CREATE FUNCTION public.moderation_blocked_user_ids_v1(",
                 "CREATE FUNCTION public.moderation_submit_content_report_v1("),
        _section(receive, "ALTER TABLE public.friend_notification_settings",
                 "CREATE FUNCTION public.follow_reception_get_v1"),
        _section(visibility, "CREATE FUNCTION public.emotion_notification_recipients_allowed(",
                 "CREATE FUNCTION public.emotion_log_feed_for_viewer("),
        _section(web, "create table public.web_push_subscriptions", "create function public.web_push_register_subscription"),
        _section(web, "create function public.web_push_enqueue_event", "create function public.web_push_enqueue_theme_due"),
        """
        alter table public.user_blocks enable row level security;
        grant select,insert,delete on public.user_blocks to service_role;
        revoke all on function public.moderation_blocked_user_ids_v1(uuid,uuid),
            public.emotion_notification_recipients_allowed(uuid,uuid[]),
            public.web_push_enqueue_event(text,uuid,uuid,uuid),public.web_push_from_emotion_log(),
            public.web_push_from_native_job()
            from public,anon,authenticated;
        grant execute on function public.moderation_blocked_user_ids_v1(uuid,uuid),
            public.emotion_notification_recipients_allowed(uuid,uuid[]),
            public.web_push_enqueue_event(text,uuid,uuid,uuid),public.web_push_from_emotion_log(),
            public.web_push_from_native_job()
            to service_role;
        commit;
        """,
    ])
