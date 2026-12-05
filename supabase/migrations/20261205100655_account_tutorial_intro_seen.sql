BEGIN;
SET LOCAL lock_timeout = '3s';
ALTER TABLE public.profiles
  ADD COLUMN tutorial_intro_seen boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN public.profiles.tutorial_intro_seen IS
  'Whether the account chose to start or close the automatically shown introduction. Separate from completion of the tutorial.';
NOTIFY pgrst, 'reload schema';
COMMIT;
