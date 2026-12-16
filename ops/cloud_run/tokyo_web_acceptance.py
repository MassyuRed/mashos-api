"""Keep one IAM-protected synthetic reader alive briefly for a separate, private Web client."""
import json
import os
from pathlib import Path
import runpy
import sys
import time

HERE = Path(__file__).resolve().parent
D = runpy.run_path(str(HERE/'tokyo_delivery.py'))
guard, emit, T = D['guard'], D['emit'], D['T']
SECONDS = 240


class WebAcceptance(D['Delivery']):
    def await_web(self, revision):
        self.stage = 'independent client window'
        guard(set(self.created)=={'primary'}, 'unexpected services')
        end = time.monotonic()+SECONDS
        emit('TOKYO_WEB_WINDOW_OPEN', SECONDS)
        while True:
            remaining = end-time.monotonic()
            if remaining<=0:
                break
            time.sleep(min(remaining, 60))
            guard(self.inspect_service('primary')==revision, 'revision change')
        # This is evidence only of availability. The other job must separately
        # confirm all real screen and PDF checks before reporting success.
        emit('TOKYO_WEB_WINDOW_CLOSED')


if __name__ == '__main__':
    trial = None
    try:
        guard(__debug__,'checks disabled')
        work = Path(os.environ['RUNNER_TEMP'])/'emlis-web-reader.json'
        if sys.argv[1:]==['build']:
            D['REC']['build'](work,bundle='delivery_bundle.py',pin=D['PIN'],cmd=D['CMD'],
                              phases=D['PHASES'],restart_after=None,rehearsal=D['offline'])
        elif sys.argv[1:]==['check']:
            if os.environ['GITHUB_RUN_ATTEMPT']=='1':
                T['identity']('urn:emlis:tokyo-offline')
                emit('GITHUB_ONLY_OK: no Google requests')
            else:
                trial=WebAcceptance(os.environ['TARGET'].strip())
                trial.start(json.loads(work.read_text()))
                emit('TOKYO_WEB_READER_CLEAN')
        else:
            raise T['Stop']('mode')
    except Exception as exc:
        T['report'](trial.stage if trial else 'local',exc)
        sys.exit(1)
