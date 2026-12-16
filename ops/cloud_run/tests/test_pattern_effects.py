"""Check the candidate against 840c2559's staged computation with no live stores."""
import asyncio
from copy import deepcopy
from hashlib import sha1
from pathlib import Path
import runpy
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from test_local_data import BASE, OPS, STAGE, load_module

process_pattern = runpy.run_path(str(OPS / "pattern_effects.py"))["process_pattern"]
SNAPSHOT, COMMIT = "emlis_pattern_snapshot", "emlis_pattern_commit"
REVISION = "0123abcd" * 8
SECRET = "private-fixture-do-not-log"
FILES = {
    f"{BASE}/astor_core.py": "409b8bfe2ce82461bc0fa6afa269622e624e6623",
    f"{BASE}/astor_patterns.py": "b5f025ba55c82afe8774750be9854ec89f20ec90",
    f"{BASE}/astor_structure_matcher.py": "b4e6f0b52fd6acee86f1d292c56f74a0c1d397d0",
    f"{BASE}/astor_analysis_insight.py": "f6b543212ef6793afdd58a5d81287be359ff0c58",
    "ai/data/config/astor_structure_dict.json": "8e1e020359888e3b4a9a5bad507dd7798520c418",
}


@pytest.fixture(scope="module")
def worker(tmp_path_factory):
    root = tmp_path_factory.mktemp("patterns")
    for name, pin in FILES.items():
        data = (OPS.parents[1] / name).read_bytes()
        assert sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == pin
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    STAGE["apply_candidate"](root, ["astor_core.py", "astor_patterns.py"], "no_local_data.patch")
    return root


@pytest.fixture
def case(worker, monkeypatch, caplog):
    for name in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "ASTOR_STRUCTURE_PATTERNS_BACKEND",
                 "ASTOR_STRUCTURE_PATTERNS_TABLE"):
        monkeypatch.delenv(name, raising=False)
    patterns, _, _, core = [load_module(monkeypatch, name, worker / BASE / (name + ".py"))
                           for name in ("astor_patterns", "astor_structure_matcher", "astor_analysis_insight",
                                        "astor_core")]
    # The reference engine gets instance-local hooks. Any real store call is a failure.
    blocked = Mock(side_effect=AssertionError("unexpected storage call"))
    monkeypatch.setattr(patterns.StructurePatternsStore, "get_user_patterns", blocked)
    monkeypatch.setattr(patterns.StructurePatternsStore, "_write", blocked)
    task = {"p_kind": "ingest", "p_input_id": str(uuid4()), "p_token": str(uuid4())}
    payload = dict(user_id=str(uuid4()), created_at="2026-12-16T07:01:02.123456+09:00",
                   emotion_details=[{"type": "不安", "strength": "strong"},
                                    {"type": "喜び", "strength": "weak"}],
                   avg_strength=2.0, memo=SECRET + "手放せない" * 20, is_secret=True)
    yield task, payload, core, patterns
    blocked.assert_not_called()
    assert not (worker / "ai/data/raw").exists() and not (worker / "ai/data/state").exists()
    assert all(v not in caplog.text for v in (SECRET, payload["user_id"], task["p_token"]))


def reference(core, payload, structures):
    """Exercise handle() including the normal matcher, replacing only its I/O hooks."""
    engine = core.AstorEngine()
    data = deepcopy(structures)
    engine._patterns.get_user_patterns = lambda uid: {"structures": data}
    engine._patterns._write = Mock()
    req = core.AstorRequest(mode=core.AstorMode.EMOTION_INGEST, emotion=core.AstorEmotionPayload(
        user_id=payload["user_id"], created_at=payload["created_at"], emotions=payload["emotion_details"],
        emotion_strength_avg=payload["avg_strength"] or 0.0, memo=payload["memo"], is_secret=payload["is_secret"]))
    assert engine.handle(req).meta["status"] == "processed"
    return data


def run(task, payload, structures):
    snapshot = {"structures": deepcopy(structures), "revision": REVISION}
    rpc = AsyncMock(side_effect=[snapshot, True])
    assert asyncio.run(process_pattern(rpc, task, payload)) == "processed"
    assert snapshot["structures"] == structures
    read, write = rpc.await_args_list
    claim = {"p_input_id": task["p_input_id"], "p_token": task["p_token"]}
    assert read.args == (SNAPSHOT, claim)
    saved = write.args[1]["p_structures"]
    assert write.args == (COMMIT, {**claim, "p_revision": REVISION, "p_structures": saved})
    return saved


@pytest.mark.parametrize("stamp", ["2026-12-15T22:01:02.123Z", "2026-12-16T07:01:02.123456+09:00",
                                   "2026-12-15T22:01:02", "2026-12-15T22:01:02.123456+00:00"])
def test_exact_multiple_emotions_private_history_and_secret_toggle(case, stamp):
    task, payload, core, patterns = case
    payload["created_at"] = stamp
    old = {"執着": {"structure_key": "執着", "triggers": [{"ts": str(i)} for i in range(50)],
                  "stats": {"count": 79, "avg_score": 0.32198765432109, "avg_intensity": 2.123456789123}},
           "preserved": {"legacy": [1, None, 3]}}
    saved = run(task, payload, old)
    assert saved == reference(core, payload, old)
    entry = saved["執着"]
    assert entry["stats"]["count"] == 80 and entry["last_updated"] == stamp
    assert len(entry["triggers"]) == 50 and entry["triggers"][0] == {"ts": "1"}
    last = entry["triggers"][-1]
    assert last["emotion"] == "Anxiety" and last["intensity"] == 3.0
    assert last["is_secret"] is True and last["ts"] == stamp and last["memo_excerpt"] == payload["memo"][:80]
    store = patterns.StructurePatternsStore()
    store.get_user_patterns = lambda uid: {"structures": saved}
    store._write = Mock()
    assert store.update_triggers_secret_by_ts(payload["user_id"], stamp, False) == len(saved) - 1
    assert last["is_secret"] is False
    store._write.assert_called_once_with(payload["user_id"], saved)


@pytest.mark.parametrize("mode", ["first", "empty", "self_insight"])
def test_first_match_no_match_and_strengthless_insight(case, mode):
    task, payload, core, _ = case
    old = {}
    if mode == "empty":
        old = {"legacy": {"stats": {"count": 4}}}
        payload.update(emotion_details=[{"type": "平穏", "strength": "weak"}], memo=None)
    elif mode == "self_insight":
        payload.update(emotion_details=[{"type": "自己理解"}], avg_strength=None,
                       memo="気づき 整理 言語化", is_secret=False)
    saved = run(task, payload, old)
    assert saved == reference(core, payload, old)
    if mode == "empty":
        assert saved == old
    elif mode == "self_insight":
        last = saved["自己理解"]["triggers"][-1]
        assert last["intensity"] is None and last["is_secret"] is False
    else:
        assert saved["執着"]["stats"]["count"] == 1


@pytest.mark.parametrize("fault", ["missing", "bad_revision", "bad_structures", "bad_stats", "matcher",
                                   "no_config", "read_failure", "lost_ack", "not_true", "conflict",
                                   "backend", "table"])
def test_uncertain_without_unscoped_io_or_replay(case, monkeypatch, fault):
    task, payload, core, patterns = case
    snapshot = {"structures": {}, "revision": REVISION}
    commit = True
    if fault == "missing":
        snapshot = None
    elif fault == "bad_revision":
        snapshot["revision"] = "g" * 64
    elif fault == "bad_structures":
        snapshot["structures"] = []
    elif fault == "bad_stats":
        snapshot["structures"] = {"執着": {"stats": {"count": SECRET}}}
    elif fault == "matcher":
        monkeypatch.setattr(core.StructureMatcher, "match", Mock(side_effect=ValueError(SECRET)))
    elif fault == "no_config":
        monkeypatch.setattr(core.StructureMatcher, "_load_config", lambda *_: {})
    elif fault == "read_failure":
        snapshot = RuntimeError(SECRET)
    elif fault == "lost_ack":
        commit = TimeoutError(SECRET)
    elif fault == "not_true":
        commit = 1
    elif fault == "conflict":
        commit = False
    elif fault == "backend":
        monkeypatch.setattr(patterns, "BACKEND_PREF", "file")
    elif fault == "table":
        monkeypatch.setattr(patterns, "PATTERNS_TABLE", "other")
    rpc = AsyncMock(side_effect=[snapshot, commit])
    assert asyncio.run(process_pattern(rpc, task, payload)) == "uncertain"
    assert rpc.await_count == (0 if fault in ("backend", "table") else
                               2 if fault in ("lost_ack", "not_true", "conflict") else 1)
