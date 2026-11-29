SET LOCAL lock_timeout = '3s';

ALTER TABLE public.account_visibility_settings
    ADD COLUMN requires_follow_approval boolean;

COMMENT ON COLUMN public.account_visibility_settings.requires_follow_approval IS
    'Null retains the legacy is_private_account approval policy. A Boolean changes follow approval only.';

NOTIFY pgrst, 'reload schema';
