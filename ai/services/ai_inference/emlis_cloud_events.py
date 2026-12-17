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
