"""Compare two aggregate samples only. Never enable a role or infer a caller identity."""
import json
import re
import sys


def changes(before, after):
    for sample in (before, after):
        if (not isinstance(sample, dict) or sample.get('visible') is not True
                or sample.get('enabled') is not True
                or any(type(sample.get(k)) is not int or sample[k] <= 0
                       for k in ('sampled_ms', 'server_us', 'reset_us'))
                or not isinstance(sample.get('polls'), dict)
                or set(sample['polls']) != {'initial', 'effects'}):
            return None
    if (not 5000 <= after['sampled_ms'] - before['sampled_ms'] <= 90000
            or any(before[k] != after[k] for k in ('server_us', 'reset_us'))):
        return None
    result = {}
    for role in ('initial', 'effects'):
        a, b = (s['polls'][role] for s in (before, after))
        for row in (a, b):
            if (not isinstance(row, dict) or type(row.get('shapes')) is not int or row['shapes'] != 1
                    or type(row.get('calls')) is not int or row['calls'] < 1
                    or not isinstance(row.get('generation'), str)
                    or not re.fullmatch('[a-f0-9]{64}', row['generation'])):
                return None
        if a['generation'] != b['generation'] or b['calls'] < a['calls']:
            return None
        result[role] = b['calls'] - a['calls']
    return result


def report(pair):
    if not isinstance(pair, list) or len(pair) != 2:
        return "Emlis-WORKER unconfirmed"
    delta = changes(*pair)
    if delta is None:
        return "Emlis-WORKER unconfirmed"
    outcome = 'observed' if min(delta.values()) >= 2 else 'unconfirmed'
    return f"Emlis-WORKER {outcome} initial={delta['initial']} effects={delta['effects']}"


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError()
    return obj


if __name__ == '__main__':
    try:
        payload = sys.stdin.buffer.read(8193)
        if len(payload) > 8192:
            raise ValueError()
        line = report(json.loads(payload, object_pairs_hook=unique))
    except (ValueError, RecursionError):
        line = "Emlis-WORKER unconfirmed"
    print(line)
    sys.exit(0 if line.startswith("Emlis-WORKER observed ") else 1)
