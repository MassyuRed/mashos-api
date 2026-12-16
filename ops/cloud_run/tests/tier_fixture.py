"""Apply the pinned entitlement reader to Q3's disposable PGlite database."""
from hashlib import sha1
import json
from pathlib import Path


def tier_sql():
    # The fixture has only the Emlis RPCs. Keep their actual migration rewrite,
    # omitting targets for other products and the unrelated Deep Insight helpers.
    path = Path(__file__).resolve().parents[3] / "supabase/migrations/20261205113000_subscription_effective_tier.sql"
    data = path.read_bytes()
    if sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != "a76ead6d1b03a5f60c46037acc0e0c98f2bcade8":
        raise ValueError("Review the effective-tier migration before updating the fixture")
    source = data.decode("utf-8")
    reader = source[source.index("create function public.subscription_effective_tier"):
                    source.index("create or replace function public.deep_insight_has_paid_plan")]
    rewrite = source[source.index("do $tier_reads$"):source.index("notify pgrst")]
    first = rewrite.index("    'public.analysis_")
    last = rewrite.index("  ] loop")
    targets = [line.rstrip(",") for line in rewrite[first:last].splitlines()
               if line.strip().startswith("'public.emlis_thread_")]
    assert len(targets) == 7
    # Only synthetic Stripe entitlement rows, no payment provider or billing writes.
    return """
        begin;
        create table public.subscription_entitlements(
            user_id uuid references auth.users on delete cascade, store text,
            plan_code text, status text, expires_at timestamptz);
        grant select on public.subscription_entitlements to service_role;
    """ + reader + rewrite[:first] + ",\n".join(targets) + "\n" + rewrite[last:] + "commit;"


def install_tier(db):
    script = tier_sql()
    db.proc.stdin.write(json.dumps({"sql": script, "script": True}) + "\n")
    db.proc.stdin.flush()
    result = json.loads(db.proc.stdout.readline())
    assert "code" not in result, result
