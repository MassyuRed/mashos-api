"""Render CLI for one interactive, owner-approved, read-only three-setting import.

Only the new per-invocation session is used. Neither Google nor Render credentials
are supplied to a download or inherited by the CLI. No persistent CLI config.
"""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import platform
import re
import runpy
import selectors
import os
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode
import zipfile

S = runpy.run_path(str(Path(__file__).with_name("measure_settings.py")))
B, require = S["BRIDGE"], S["require"]
OWNER_WORKER = "cbe42fa22c68131fe82001632475040e71a756c1e33acad5253e7b6ab21bfe3e"
URL = "https://github.com/render-oss/cli/releases/download/v2.44.0/cli_2.44.0_linux_amd64.zip"
ZIP_SHA = "7c4c81b8a5291176d9cebd5c716bf06dab31e258559eb60abded8844ddd3754d"
LINK = re.compile(rb"https://dashboard\.render\.com/device-authorization/[a-zA-Z0-9_-]{8,64}")
LOGIN_OK = b"Login successful! CLI token saved."
LOGOUT_OK = b"Successfully logged out of Render."


def install(folder):
    require(platform.machine() in {"x86_64","amd64"} and sys.platform == "linux","cli-platform")
    archive = folder/"release.zip"
    proc = subprocess.run(["curl","-q","-fsSL","--proto","=https","--proto-redir","=https",
                           "--retry","2","--max-time","90","--max-filesize","100000000",
                           "-o",str(archive),URL],env={"PATH":"/usr/bin:/bin","HOME":str(folder)},
                          stdin=subprocess.DEVNULL,capture_output=True,timeout=290)
    require(proc.returncode == 0 and hashlib.sha256(archive.read_bytes()).hexdigest()==ZIP_SHA,"cli-release")
    binary = folder/"render"
    with zipfile.ZipFile(archive) as release:
        binary.write_bytes(release.read("cli_v2.44.0"))
    binary.chmod(0o700)
    return str(binary)


def environment(home):
    path = home/".render"/"cli.yaml"
    return dict(HOME=str(home),PATH=str(home/"empty"),RENDER_CLI_CONFIG_PATH=str(path),
                RENDER_CLI_CONFIG_DIR=str(path.parent),RENDER_CLI_DISABLE_ANALYTICS="1",
                RENDER_CLI_DISABLE_UPDATE_NOTIFIER="1",NO_COLOR="1")


def login(binary, env):
    # stderr may contain untrusted response data. Only inspect fixed error
    # markers in an unlinked file in the same private RAM directory as config.
    with tempfile.TemporaryFile(dir=env["HOME"]) as errors, \
            subprocess.Popen([binary,"login","-o","text"],env=env,cwd=env["HOME"],
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=errors) as proc:
        try:
            shown = False
            data = bytearray()
            until = time.monotonic()+930
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout,selectors.EVENT_READ)
                while True:
                    require(sel.select(max(0,until-time.monotonic())),
                            "cli-wait-timeout" if shown else "cli-timeout")
                    chunk = os.read(proc.stdout.fileno(),4096)
                    if not chunk:
                        break
                    data.extend(chunk)
                    require(len(data)<=16384,"cli-output")
                    for line in data.splitlines(keepends=True):
                        if not shown and line.endswith(b"\n") and LINK.fullmatch(line.strip()):
                            print("今すぐ下のリンクを開き、Renderで「Authorize CLI」を押してください。",flush=True)
                            print(line.strip().decode("ascii"),flush=True)
                            print("承認待ちです。押したらこの画面に戻ってください。STOP が出たらリンクは使えません。",flush=True)
                            shown = True
            rc = proc.wait(timeout=10)
            require(shown, "cli-link" if b"Complete login" in data or LOGIN_OK in data else "cli-start")
            if rc or LOGIN_OK not in data.splitlines():
                errors.seek(0)
                reason = errors.read(8192).lower()
                print("承認の受付は終了しました。上のリンクは使わないでください。",flush=True)
                if not rc:
                    require(False, "cli-confirm")
                if b"timed out" in reason or b"expired_token" in reason:
                    require(False, "cli-wait-expired")
                if b"access_denied" in reason:
                    require(False, "cli-wait-denied")
                require(False, "cli-wait-ended")
        finally:
            if proc.poll() is None:
                proc.kill()


def session_key(path):
    # Only read the new login's own v2.44.0 YAML, never an existing config.
    require(not path.is_symlink() and path.is_file() and path.stat().st_size<=32768
            and not path.stat().st_mode & 0o077,"cli-file")
    data = path.read_text()
    block, = re.findall(r"^api:\n((?:[ ]+[^\n]*\n?)+)",data,re.M)
    require(re.search(r"^ +host: https://api\.render\.com/v1/?$",block,re.M),"cli-host")
    key, = re.findall(r"^ +key: ([!-~]+)$",block,re.M)
    require(re.fullmatch(r"[A-Za-z0-9._~+/=-]{16,16384}",key),"cli-session")
    return key


def only_worker(read):
    queries = {"?"+urlencode({"name":n,"type":t,"includePreviews":"false","limit":"2"}):role
               for role,(n,t) in B["SERVICES"].items()}
    allowed = set()
    def get(path):
        if path in queries:
            role = queries.pop(path)
            rows = read(path)
            if role=="worker":
                require(isinstance(rows,list) and len(rows)==1,"render-match-worker")
                worker = rows[0]["service"]
                identity = worker["ownerId"]+":"+worker["id"]
                require(hashlib.sha256(identity.encode()).hexdigest()==OWNER_WORKER,"cli-worker")
                allowed.update("/"+worker["id"]+"/env-vars/"+name for name in S["NAMES"])
            return rows
        require(not queries and path in allowed,"cli-scope")
        allowed.remove(path)
        return read(path)
    return get


def logout(binary,env):
    try:
        result = subprocess.run([binary,"logout","-o","text"],env=env,cwd=env["HOME"],
                                stdin=subprocess.DEVNULL,capture_output=True,timeout=45)
        if result.returncode==0 and LOGOUT_OK in result.stdout.splitlines():
            print("今回のRender認証を解除しました。",flush=True)
            return
    except (Exception,KeyboardInterrupt):
        pass
    raise SystemExit("Emlis-STOP check-cli-revocation") from None


def source():
    return owner_session(only_worker)


@contextmanager
def owner_session(restrict):
    require(sys.stdin.isatty() and sys.stdout.isatty(),"private-terminal")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as private, tempfile.TemporaryDirectory() as tmp:
        env = environment(Path(private))
        config = Path(env["RENDER_CLI_CONFIG_PATH"])
        binary = install(Path(tmp))
        signed_in = False
        try:
            login(binary,env)
            signed_in = True
            yield restrict(B["service_reader"](session_key(config)))
        finally:
            # An interrupted login can still have written a session. Logout
            # before doing any Google write, including if a source read failed.
            if signed_in or (config.is_file() and re.search(rb"^ +key:",config.read_bytes(),re.M)):
                logout(binary,env)
