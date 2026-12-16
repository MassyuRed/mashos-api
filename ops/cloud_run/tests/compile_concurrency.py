"""Pack only the disposable SQL and Python fixtures for the isolated concurrency checks."""
from pathlib import Path
import shutil
import sys

from test_pattern_privacy_postgres import compile_privacy

HERE = Path(__file__).resolve().parent


def assemble(target):
    target.mkdir(mode=0o700)
    for name in ("test_claim_race.py", "test_queue_pressure.py", "recovery_model.sql",
                 "test_pattern_privacy_postgres.py", "test_retention_race.py",
                 "test_schedule_race.py", "schedule_once.sql",
                 "submission_key.sql", "submission_retention.sql", "prune_submission_retention.sql"):
        shutil.copyfile(HERE / name, target / name)
    (target / "compiled_privacy.sql").write_text(compile_privacy(), encoding="utf-8")
    shutil.copyfile(HERE.parent / "Dockerfile.race", target / "Dockerfile")


if __name__ == "__main__":
    assemble(Path(sys.argv[1]))
