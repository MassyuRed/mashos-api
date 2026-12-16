"""Compare two in-memory effective configurations, without opening credentials."""
import re
from uuid import UUID
from zoneinfo import ZoneInfo


def _checked(config):
    # Only the selected effective values are allowed. Never use env dumps.
    flags = {"fcm", "web", "report_default", "fcm_queue", "worker_queue", "feed_queue"}
    if type(config) is not dict or set(config) != flags | {
            "settings_view", "report_table", "report_time", "report_zone",
            "vapid_key_id", "web_allowlist", "settings_version"}:
        return None
    if (any(type(config[k]) is not bool for k in flags)
            or not config["worker_queue"] or not config["feed_queue"]
            or (config["fcm"] and not config["fcm_queue"])
            or config["settings_view"] != "emotion_notification_settings"
            or config["report_table"] != "report_distribution_user_settings"
            or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", config["report_time"])
            or not re.fullmatch("[a-f0-9]{64}", config["settings_version"])):
        return None
    ZoneInfo(config["report_zone"])
    if config["web"]:
        if not re.fullmatch("[a-f0-9]{64}", config["vapid_key_id"]):
            return None
    elif config["vapid_key_id"] is not None:
        return None
    # Absent means unrestricted. An empty allowlist and a missing allowlist differ.
    users = config["web_allowlist"]
    if users is not None:
        if type(users) is not list or any(str(UUID(u)) != u or not UUID(u).int for u in users):
            return None
        return {**config, "web_allowlist": frozenset(users)}
    return config


def handoff_matches(before, candidate):
    """No identifiers, key values or exceptions are returned or logged."""
    try:
        old = _checked(before)
        return old is not None and old == _checked(candidate)
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        return False
