"""One isolated Tokyo notification and aggregate recovery trial, after offline rehearsal."""
import json
import os
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
REC = runpy.run_path(str(HERE/'tokyo_recover.py'))
T = REC['T']
PHASES = runpy.run_path(str(HERE/'durable_entry.py'))['PHASES']
PIN = 'dfe0fc72dc617595c0398b14cfcbf7dc29411e99e6f621aa13a034f1f0408a45'


class Durable(REC['Recovery']):
    phases = PHASES
    restart_after = 'after'


if __name__ == '__main__':
    trial = None
    try:
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-durable.json'
        if sys.argv[1:] == ['build']:
            REC['build'](work, bundle='durable_bundle.py', pin=PIN,
                         cmd=['python','-IB','ops/cloud_run/durable_entry.py'],
                         phases=PHASES, restart_after=Durable.restart_after)
        elif sys.argv[1:] == ['check']:
            if os.environ['GITHUB_RUN_ATTEMPT'] == '1':
                T['identity']('urn:emlis:tokyo-offline')
                T['emit']('GITHUB_ONLY_OK: no Google requests')
            else:
                trial = Durable(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
