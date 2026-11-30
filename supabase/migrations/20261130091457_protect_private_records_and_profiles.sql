-- The app reads and writes profiles through the authenticated account and follow APIs.
-- Those APIs own the public projection and keep notification and plan fields server-side.
begin;

revoke all on table public.profiles from public, anon, authenticated;
drop policy if exists "Profiles are readable by everyone" on public.profiles;
drop policy if exists profiles_select_authenticated on public.profiles;
drop policy if exists users_can_insert_profiles_dev on public.profiles;
drop policy if exists "Users can update their own profile" on public.profiles;

-- Input is saved by the API after resolving the owner from the authenticated session.
-- Keep existing owner-only reads and deletions for authenticated callers.
revoke all on table public.emotions from public, anon, authenticated;
grant select, delete on table public.emotions to authenticated;
drop policy if exists "allow insert for anon" on public.emotions;
drop policy if exists "allow select for anon" on public.emotions;
alter policy "Allow select own emotions" on public.emotions
    to authenticated using ((select auth.uid()) = user_id);
alter policy emotions_delete_own on public.emotions
    to authenticated using ((select auth.uid()) = user_id);

-- Both views run as the caller and preserve the owner-only visibility of emotions.
revoke all on table public.v_emotion_inputs, public.v_emotion_selections from public, anon;

-- The legacy MyModel Q&A endpoints have no active client callers.
revoke all on function public.mymodel_qna_list_v1(uuid, uuid, text, integer),
    public.mymodel_qna_unread_v1(uuid, uuid, text)
    from public, anon, authenticated;

notify pgrst, 'reload schema';

commit;
