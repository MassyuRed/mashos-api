"""Prototype for the isolated scheduled push rehearsal. No live FCM integration.

Each sending transition commits before crossing the provider boundary. A
crash after that transition can mean no delivery at all. The sender has no
permission in this protocol to infer a failure and retry an uncertain call.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from uuid import UUID


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Request:
    user: UUID
    day: str
    target_hash: str
    message_hash: str

    @classmethod
    def build(cls, user, token, title, body, data):
        return cls(user, data["distribution_key"], _digest(token), _digest([title, body, data]))

    def fields(self):
        return self.user, self.day, self.target_hash, self.message_hash


def guard(conn):
    if (not __debug__ or not conn.autocommit or conn.info.server_version // 10000 != 17
            or conn.execute("""select current_database(),
                 obj_description(to_regnamespace('trial_push'),'pg_namespace')""").fetchone()
            != ("emlis_disposable_push", "offline scheduled push rehearsal 1")):
        raise RuntimeError("requires the scheduled push rehearsal fixture")


def prepare(conn, request, ids):
    """A prepared attempt has never had permission to contact the provider."""
    guard(conn)
    with conn.transaction():
        conn.execute("""insert into trial_push.attempts
            (user_id,distribution_key,target_hash,message_hash,candidates,state)
            values (%s,%s,%s,%s,%s,'prepared') on conflict (user_id,distribution_key) do nothing""",
            (*request.fields(), ids))
        row = conn.execute("""select attempt from trial_push.attempts
            where user_id=%s and distribution_key=%s and target_hash=%s and message_hash=%s
              and candidates=%s::int[] and state='prepared'""", (*request.fields(), ids)).fetchone()
        return row[0] if row else None


def begin_send(conn, request, attempt):
    """A stale or competing reader may not dispatch even if it saw a candidate."""
    guard(conn)
    row = conn.execute("""update trial_push.attempts a set state='sending'
        where user_id=%s and distribution_key=%s and target_hash=%s and message_hash=%s
          and attempt=%s and state='prepared'
          and exists (select from trial_push.settings s
                      where s.user_id=a.user_id and s.notification_enabled)
          and not exists (select from trial_push.deliveries d
                          where (d.user_id,d.distribution_key)=(a.user_id,a.distribution_key))
          and candidates=array(select c.id from trial_push.candidates c
                            where (c.user_id,c.distribution_key)=(a.user_id,a.distribution_key)
                              and c.delivered_at is null order by c.id)
        returning attempt""", (*request.fields(), attempt)).fetchone()
    return row == (attempt,)


def reconcile(conn, lookup):
    """Only a single matching, authenticated acceptance may repair a bundle.

    The supplied lookup emulates a trusted provider record for one attempt.
    Real FCM responses in this candidate do not provide this lookup contract.
    """
    guard(conn)
    pending = conn.execute("""select attempt,user_id,distribution_key,target_hash,message_hash,candidates
        from trial_push.attempts where state in ('sending','hold') order by attempt""").fetchall()
    for attempt, user, day, target, message, ids in pending:
        try:
            evidence = lookup(attempt)
        except TimeoutError:
            evidence = []
        matched = (len(evidence) == 1 and len(evidence[0]) == 7 and isinstance(evidence[0][0], UUID)
                   and evidence[0][1:] == (attempt, user, day, target, message, "accepted"))
        with conn.transaction():
            current = conn.execute("""select state from trial_push.attempts
                where attempt=%s for update""", (attempt,)).fetchone()
            if current not in (("sending",), ("hold",)):
                continue
            candidates = conn.execute("""select id from trial_push.candidates
                where user_id=%s and distribution_key=%s and delivered_at is null order by id for update""",
                (user, day)).fetchall()
            delivery = conn.execute("""select send_status,attempt from trial_push.deliveries
                where user_id=%s and distribution_key=%s for update""", (user, day)).fetchone()
            if not matched or [r[0] for r in candidates] != ids or delivery not in (None, ("sent", attempt)):
                conn.execute("update trial_push.attempts set state='hold' where attempt=%s", (attempt,))
                continue
            if delivery is None:
                conn.execute("insert into trial_push.deliveries values (%s,%s,'sent',%s)", (user, day, attempt))
            conn.execute("""update trial_push.candidates set delivered_at=clock_timestamp()
                where id=any(%s) and delivered_at is null""", (ids,))
            conn.execute("""update trial_push.attempts set state='accepted',provider_id=%s
                where attempt=%s""", (evidence[0][0], attempt))
