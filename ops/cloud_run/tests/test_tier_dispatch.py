"""Entitlements can change while the cached profile still says premium."""
import pytest

from test_dispatch import seed, ready, take
from test_recovery_model import model, rows, state


def entitlement(db, user, plan, status, days):
    rows(db, """insert into public.subscription_entitlements
        (user_id, store, plan_code, status, expires_at)
        values ($1,'stripe',$2,$3,statement_timestamp()+$4::int*interval '1 day')""",
         user, plan, status, days)


@pytest.mark.parametrize("plan,status,days,expected", [
    ("premium", "active", -1, "free"),
    ("plus", "active", 1, "plus"),
    ("premium", "cancelled", 1, "premium"),
])
def test_approval_matches_effective_thread_tier(model, plan, status, days, expected):
    user, key = seed(model, "premium")
    entitlement(model, user, plan, status, days)
    assert ready(model, user, key)
    assert rows(model, """select approved_tier, public.emlis_thread_read($1,$2,null)->>'tier' as tier
        from recovery_model.jobs where input_id=$2""", user, key) == [
        {"approved_tier": expected, "tier": expected}]
    assert take(model)["input_id"] == key


@pytest.mark.parametrize("downgrade", [False, True], ids=["expired", "plus-only"])
def test_expiry_before_take_is_quarantined(model, downgrade):
    user, key = seed(model, "premium")
    entitlement(model, user, "premium", "active", 1)
    assert ready(model, user, key)
    rows(model, """update public.subscription_entitlements
        set expires_at=statement_timestamp()-interval '1 day' where user_id=$1""", user)
    if downgrade:
        entitlement(model, user, "plus", "active", 1)
    assert take(model) is None
    assert state(model, key) == [{"state": "quarantined"}]
    assert not ready(model, user, key)
