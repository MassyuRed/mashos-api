"""Same seven bounded values. The ready signal now requires Gemma itself."""
import sys
import time
import json
import http.client
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import status


def check():
    info = status.check()
    info["gemma"] = False
    if info["local"] == "ready":
        conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=3)
        try:
            meta = json.loads(Path("/opt/emlis-gemma/run/backend.json").read_bytes())
            conn.request("GET", "/healthz")
            r = conn.getresponse()
            info["gemma"] = (meta["state"] == "ready" and -4 <= time.time()-meta["utc"] <= 35
                             and r.status == 200 and r.getheader("X-Emlis-Backend") == "gemma-4-26B-A4B-it-Q4_0"
                             and json.loads(r.read(512)) == {"status":"ok"})
        except Exception:
            pass
        finally:
            conn.close()
    return info


if __name__ == "__main__":
    print(json.dumps(check(),separators=(",",":")))
