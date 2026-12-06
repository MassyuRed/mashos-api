BEGIN;

-- Image use still records the original receipt for repeat requests. Every
-- plan can now record its first use of a Piece regardless of previous usage.
CREATE OR REPLACE FUNCTION public.piece_append_quota_consumption_v2(
    p_owner_user_id uuid, p_piece_id uuid, p_tier text, p_at_time timestamptz,
    p_idempotency_key_hash text, p_reason text
) RETURNS uuid LANGUAGE plpgsql SET search_path = pg_catalog AS $append_quota$
DECLARE
    month_value text := to_char(p_at_time AT TIME ZONE 'Asia/Tokyo', 'YYYY-MM');
    receipt_id uuid;
BEGIN
    INSERT INTO public.piece_quota_consumptions(owner_user_id,piece_id,month_key,
        subscription_tier_at_consumption,consumed_at,save_idempotency_key_hash,reason)
        VALUES (p_owner_user_id,p_piece_id,month_value,p_tier,p_at_time,p_idempotency_key_hash,p_reason)
        RETURNING consumption_id INTO receipt_id;
    RETURN receipt_id;
END;
$append_quota$;

REVOKE ALL ON FUNCTION public.piece_append_quota_consumption_v2(uuid,uuid,text,timestamptz,text,text)
    FROM PUBLIC, anon, authenticated, service_role;

COMMIT;
