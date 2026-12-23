-- Run only after the matching revised notice is reviewed and deployed.
-- Never reuse the prior immutable document version or grant consent on a user's behalf.
BEGIN;
DO $activate$
BEGIN
    UPDATE emlis_health_consent.active_document SET version = 'emlis-20261223-v2'
    WHERE singleton AND version = 'emlis-20261223-v1';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unexpected active consent document; stop and review';
    END IF;
END;
$activate$;
NOTIFY pgrst, 'reload schema';
COMMIT;
