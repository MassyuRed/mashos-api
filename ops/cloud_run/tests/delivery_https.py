"""Read only the synthetic chart route across loopback TLS. Run as a standalone process."""
import httpx
import os
from pathlib import Path
import sys
import threading
import time
import uvicorn


def main():
    if not __debug__ or os.geteuid() == 0 or 'K_SERVICE' in os.environ or len(sys.argv) != 1:
        raise SystemExit('Only local, non-root exercises are allowed')
    base, pg, key, cert = (Path(os.environ[k]).resolve(strict=True) for k in (
        'EMLIS_DELIVERY_STAGE', 'EMLIS_TEST_PG_BIN', 'EMLIS_TEST_LOCAL_KEY', 'EMLIS_TEST_LOCAL_CERT'))
    os.environ.clear()
    os.environ.update(HOME='/tmp', PATH=os.defpath, LC_ALL='C', PYTHON_DOTENV_DISABLED='1',
                      ACTIVE_USERS_MIDDLEWARE_ENABLED='false')
    sys.path[:0] = [str(base/'stages/api/ai/services/ai_inference'), str(base/'ops/cloud_run'), str(base)]
    import web_graph_data
    import delivery_probe as probe
    from durable_entry import offline_transports

    def loopback(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo'):
            host = args[1][0] if event == 'socket.connect' else args[0]
            if host == '127.0.0.1':
                return
        offline_transports(event, args)

    sys.addaudithook(loopback)
    with web_graph_data.isolated_pg(pg) as (writer, reader):
        probe.install(writer, 'local')
        app = probe.chart_app(reader, 'local')
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=3181,
            access_log=False, ssl_keyfile=str(key), ssl_certfile=str(cert), log_level='error', lifespan='off'))
        runner = threading.Thread(target=server.run, daemon=True)
        runner.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            with httpx.Client(base_url='https://127.0.0.1:3181', verify=str(cert), trust_env=False) as client:
                probe.exercise(writer, client, {})
        finally:
            server.should_exit = True
            runner.join(5)
            assert not runner.is_alive()
    print('LOCAL_PG_REMOVED')


if __name__ == '__main__':
    main()
