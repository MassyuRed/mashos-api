"""Self-contained Cloud Shell ZIP entry point. No gcloud, account changes, registry pushes or host mounts."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

ROLES = ("db", "api", "worker", "push", "daily")
HTTP_TEST = """
import http.client as http, subprocess, sys, time
p = subprocess.Popen([sys.executable, '-B', 'sandbox_entry.py'])
def request(path):
    conn = http.HTTPConnection('127.0.0.1', 8080, timeout=3)
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()
try:
    end = time.monotonic() + 135
    while p.poll() is None and time.monotonic() < end:
        try:
            result = request('/healthz')
        except ConnectionRefusedError:
            time.sleep(0.4)
            continue
        if result != (200, b'{"status":"ok"}') or request('/emotion/submit') != (404, b''):
            raise SystemExit(2)
        print('HTTP CHECK PASSED')
        break
    else:
        raise SystemExit(3)
finally:
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
"""


def docker(*args, payload=None, timeout=240):
    proc = subprocess.run(["docker", *args], input=payload, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=False, timeout=timeout)
    out = proc.stdout.decode("utf-8", errors="replace")
    if proc.returncode:
        # Never ask the operator to send a full build log.
        package = re.search(r"No matching distribution found for ([a-zA-Z0-9_.-]+)", out)
        label = "build" if args[0] == "build" else "run"
        if package:
            label += " dependency " + package[1]
        elif "toomanyrequests" in out.lower():
            label += " registry limit"
        elif "no space left" in out.lower():
            label += " disk full"
        elif "permission denied" in out.lower():
            label += " permission denied"
        elif "could not resolve" in out.lower() or "temporary failure" in out.lower():
            label += " network"
        elif "AssertionError" in out:
            label += " assertion"
        raise RuntimeError(label + " exit " + str(proc.returncode))
    return out


def check(role, payload):
    with TemporaryDirectory(prefix="emlis-docker-") as tmp:
        iid = Path(tmp) / "image.id"
        docker("build", "--platform=linux/amd64", "--load", "--progress=plain",
               "--iidfile", str(iid), "-", payload=payload, timeout=900)
        image = iid.read_text().strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise RuntimeError("missing local image ID")
        common = ["run", "--rm", "--pull=never", "--network=none", "--read-only",
                  "--tmpfs", "/tmp:rw,nosuid,nodev,size=384m,mode=1777", "--shm-size=192m",
                  "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cidfile", str(Path(tmp) / "id")]
        try:
            if role == "api":
                out = docker(*common, "--env=PORT=8080", image, "python", "-B", "-c", HTTP_TEST)
                if "HTTP CHECK PASSED" not in out.splitlines():
                    raise RuntimeError("health probe incomplete")
            else:
                out = docker(*common, image)
                if role == "db":
                    if not re.search(r"(?m)^4 passed(?:, [0-9]+ warnings?)? in ", out):
                        raise RuntimeError("database race or load checks not confirmed")
                    metrics = re.findall(
                        r"(?m)^QUEUE count=(?:1|10|100) first_ms=[0-9]+[.][0-9]{3}"
                        r" median_ms=[0-9]+[.][0-9]{3} p95_ms=[0-9]+[.][0-9]{3}"
                        r" last_ms=[0-9]+[.][0-9]{3} max_queue_ms=[0-9]+[.][0-9]{3}$", out)
                    if [line.split()[1] for line in metrics] != ["count=1", "count=10", "count=100"]:
                        raise RuntimeError("missing queue measurements")
                    for line in metrics:
                        print(line, flush=True)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            # A timed-out client can leave its own test container running.
            cid = Path(tmp) / "id"
            if cid.exists() and re.fullmatch("[0-9a-f]{64}", cid.read_text().strip()):
                subprocess.run(["docker", "rm", "-f", cid.read_text().strip()],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            raise
        return image[7:19]


def main(path, selected):
    if any(role not in ROLES for role in selected):
        raise SystemExit("Select db, api, worker, push or daily.")
    roles = tuple(dict.fromkeys(selected)) or ROLES
    failed = []
    with zipfile.ZipFile(path) as package:
        pins = json.loads(package.read("inputs.json"))
        if set(pins) != set(ROLES):
            raise SystemExit("Wrong package contents")
        # Verify before initiating any build. Never extract to the host.
        for role in roles:
            if sha256(package.read(role + ".tar")).hexdigest() != pins[role]:
                raise SystemExit("Input checksum mismatch")
        print("Emlis | local Docker checks only | no deployment", flush=True)
        for role in roles:
            print("Checking " + role + " ...", flush=True)
            try:
                image = check(role, package.read(role + ".tar"))
            except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                print("FAIL", role, detail, flush=True)
                failed.append(role)
            else:
                print("PASS", role, image, flush=True)
    print("Emlis:", len(roles)-len(failed), "/", len(roles), "passed", flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main(sys.argv[0], sys.argv[1:]))
