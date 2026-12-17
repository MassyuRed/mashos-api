"""Assemble a fresh candidate or rollback API for the isolated login checks."""
import argparse
import hashlib
from pathlib import Path
import runpy

OPS = Path(__file__).resolve().parent
BASE = runpy.run_path(str(OPS / "stage.py"))
REMOVE = runpy.run_path(str(OPS / "retire_input_secret.py"))
PIN = "0fd296b983024429084af2370a07cde19f57eb5100e83a4bd91b2fba3bfb0cfd"


def stage(dest, rollback=False):
    dest = Path(dest).resolve()
    if dest.is_relative_to(OPS.parents[1]) or dest.exists():
        raise ValueError("Use a new directory outside the API checkout")
    BASE["stage"](OPS.parents[1], "api", dest, candidate=not rollback, rollback=rollback)
    REMOVE["retire"](dest)
    source = dest / BASE["INFERENCE"]
    name = "supabase_auth_token_cache.py"
    if hashlib.sha256((source / name).read_bytes()).hexdigest() != PIN:
        raise ValueError("Unexpected authorization source")
    BASE["apply_candidate"](dest, [name], "login_expiry.patch")
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    stage(args.new_directory, args.rollback)
