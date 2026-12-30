"""Allow only coarse application metrics outside the Tokyo container process."""
import json
import logging
import os
import time

_sink = None
_role = None
_last_pulse = None
_events = frozenset({"boot", "ready", "poll", "stopping", "warning", "error", "submit",
                     "thread", "piece", "other", "complete", "question", "no_call", "deferred"})


def metric(event, *, status=0, elapsed_ms=0):
    if _sink is None:
        return
    try:
        if type(event) is not str or event not in _events or type(status) is not int:
            return
        if type(elapsed_ms) not in (int, float) or not 0 <= elapsed_ms <= 86400000:
            return
        item = {"role": _role, "event": event, "ms": round(elapsed_ms),
                "status": status if 100 <= status < 600 else 0,
                "severity": "ERROR" if event == "error" or status >= 500 else
                            "WARNING" if event in {"warning", "deferred"} else "INFO"}
        os.write(_sink, (json.dumps(item, separators=(",", ":")) + "\n").encode())
    except (OSError, TypeError, ValueError, OverflowError):
        pass  # No logging failure can invalidate a completed request.


def request_metric(path, status, elapsed_ms):
    if _sink is None:
        return
    op = ("submit" if path == "/emotion/submit" else "thread" if path.startswith("/emlis/threads/")
          else "piece" if path.startswith("/emotion/piece/") else "other")
    if op == "submit" or elapsed_ms >= 700 or status >= 500:
        metric(op, status=status, elapsed_ms=elapsed_ms)


def pulse():
    global _last_pulse
    now = time.monotonic()
    if _last_pulse is None or now - _last_pulse >= 60:
        _last_pulse = now
        metric("poll")


class SeverityOnly(logging.Handler):
    def emit(self, record):
        # Do not format record.msg, args, request paths, exception or stack data.
        metric("error" if record.levelno >= logging.ERROR else "warning")


def install(role):
    global _sink, _role
    if role not in ("api", "worker"):
        raise ValueError("Invalid runtime")
    if _sink is not None:
        if role != _role:
            raise RuntimeError("Mixed runtime")
        return
    _role = role
    _sink = os.dup(1)
    with open(os.devnull, "wb") as null:
        os.dup2(null.fileno(), 1)
        os.dup2(null.fileno(), 2)
    logging.getLogger().addHandler(SeverityOnly(logging.WARNING))
    metric("boot")


# Never copy strings from exceptions, requests or model output. Only enumerated
# values and the upstream status code may cross the cloud log boundary.
_REPLY_STAGES = frozenset({
    "consent", "request_build", "transport", "transport_timeout", "http_status",
    "response_size", "response_json", "response_contract", "generation_length",
    "generation_finish", "reply_validation", "deadline", "answer_review", "internal",
})
_REPLY_REASONS = frozenset({
    "reply_binding", "empty_reply", "reply_length", "internal_format", "question_marker",
    "question_ending", "control_character", "initial_observation_source",
    "initial_observation_follow", "initial_observation_added_experience",
    "initial_observation_preference_time", "initial_observation_learned_event_change",
    "initial_observation_loan_direction", "initial_observation_unwritten_availability_change",
    "initial_observation_availability_polarity", "initial_feeling_source",
    "initial_feeling_first_person", "direct_feeling_first_person",
    "direct_feeling_instruction_echo", "direct_feeling_quote_source",
    "bound_answer_source", "bound_answer_follow_repetition", "bound_answer_follow_experience",
    "answer_conflict", "reported_as_witnessed", "unwritten_pain",
})


def reply_diagnostic(stage, status, reason, *, recovered=False):
    """Same body-free diagnosis for one private operation and anonymous metrics."""
    item = {
        "stage": stage if type(stage) is str and stage in _REPLY_STAGES else "internal",
        "http_status": status if type(status) is int and 100 <= status <= 599 else None,
        "reason": reason if type(reason) is str and reason in _REPLY_REASONS else None,
        "outcome": "recomposed" if recovered is True else "failed",
    }
    if _sink is not None:
        try:
            event = dict(item, role=_role, event="reply_issue", severity="WARNING")
            os.write(_sink, (json.dumps(event, separators=(",", ":")) + "\n").encode())
        except (OSError, TypeError, ValueError, OverflowError):
            pass
    return item
