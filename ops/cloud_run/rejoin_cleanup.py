"""Mixin for the reconnect-only driver. Does not issue create, run or restart requests."""
from http.client import IncompleteRead
from json import JSONDecodeError
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

TRANSIENT = (409, 429, 500, 502, 503, 504)
DISCONNECTED = (URLError, TimeoutError, ConnectionError, IncompleteRead, JSONDecodeError)


def cleanup_checks(T):
    Stop, emit = T['Stop'], T['emit']

    class CleanupChecks:
        def remove(self, role):
            # Keep the existing service create ambiguity and ownership checks.
            # A failed trial may get just one cleanup pass, in Recovery.start.
            # If the delete operation timed out or its read-back is lagging,
            # re-read the same named object and its ownership before trying again.
            deadline = time.monotonic() + 190
            for attempt in range(3):
                try:
                    return super().remove(role)
                except Stop as exc:
                    if str(exc) not in ('timeout', 'still present'):
                        raise
                except HTTPError as exc:
                    # Resident already retries transient service errors four times.
                    if role in ('primary', 'standby') or exc.code not in TRANSIENT:
                        raise
                except DISCONNECTED:
                    if role in ('primary', 'standby'):
                        raise
                if attempt == 2 or time.monotonic() >= deadline:
                    raise Stop('run deletion unconfirmed ' + role)
                time.sleep(4)

        def drop(self):
            # A dropped DELETE response is ambiguous. Never repeat the write
            # without a fresh read and the original SQL nonce/region checks.
            self.stage = 'delete postgres'
            deadline = time.monotonic() + 850
            deleted = False
            while time.monotonic() < deadline:
                try:
                    try:
                        state = self.call(self.server)
                    except HTTPError as exc:
                        if exc.code == 404 and (self.seen or deleted):
                            emit('POSTGRES_REMOVED')
                            return
                        if exc.code == 403 and deleted:
                            emit('POSTGRES_DELETE_OPERATION_DONE')
                            return
                        if exc.code != 404:
                            raise
                    else:
                        self.inspect(state)
                        if not deleted and state.get('state') not in ('PENDING_CREATE', 'PENDING_DELETE'):
                            op = self.call(self.server, method='DELETE')
                            emit('SQL_DELETE_ACCEPTED')
                            try:
                                self.poll(op, min(650, max(0, deadline - time.monotonic())))
                                deleted = True
                            except HTTPError as exc:
                                if exc.code not in (403, 404):
                                    raise
                            except Stop as exc:
                                if str(exc) != 'sql timeout':
                                    raise
                except HTTPError as exc:
                    if exc.code not in TRANSIENT:
                        raise
                except DISCONNECTED:
                    pass
                time.sleep(4 if deleted else 9)
            raise Stop('deletion unconfirmed')

        def remove_secret(self):
            attempted = False
            for n in range(4):
                try:
                    try:
                        tag = self.inspect_secret()
                    except HTTPError as exc:
                        if exc.code == 404 and attempted:
                            emit('TRIAL_SECRET_REMOVED')
                            return
                        raise
                    if n < 3:
                        self.stage = 'secret delete'
                        attempted = True
                        self.call(self.secret + '?' + urlencode({'etag': tag}), method='DELETE')
                        continue
                except HTTPError as exc:
                    if exc.code not in TRANSIENT:
                        raise
                except DISCONNECTED:
                    pass
                if n < 3:
                    time.sleep(4)
            raise Stop('secret deletion unconfirmed')

    return CleanupChecks
