"""Serial Docker Registry v2 uploads for one already tested, local trial image."""
import base64
import gzip
from hashlib import sha256
from http import client
import io
import json
import re
import subprocess
import tarfile
import tempfile
import time
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit


HOST = "asia-northeast1-docker.pkg.dev"
MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"
CONFIG = "application/vnd.docker.container.image.v1+json"
LAYER = "application/vnd.docker.image.rootfs.diff.tar.gzip"
LIMIT = 4 * 1024 * 1024


class _Stop(Exception):
    """Only fixed, non-sensitive reason codes."""


class _Again(_Stop):
    pass


def _require(ok, label):
    if not ok:
        raise _Stop(label)


def _retry(action):
    for delay in (0, 2, 6, 15):
        if delay:
            time.sleep(delay)
        try:
            return action()
        except _Again:
            if delay == 15:
                raise


def _connection():
    # No redirects, proxy configuration, or dynamic hosts. Default verified TLS.
    return client.HTTPSConnection(HOST, timeout=180, blocksize=256 * 1024)


def _http(method, path, auth, stage, expected, body=None, size=0, media=None):
    headers = {"Authorization": auth}
    if method in ("POST", "PUT"):
        headers.update({"Content-Length": str(size), "Content-Type": media or "application/octet-stream"})
    if stage == "manifest":
        headers["Accept"] = MANIFEST
    conn = _connection()
    try:
        conn.request(method, path, body=body, headers=headers, encode_chunked=False)
        response = conn.getresponse()
        status = response.status
        if status not in expected:
            if status in (408, 425, 429, 500, 502, 503, 504) or status == 404 and stage == "start":
                raise _Again(stage + ("-quota" if status == 429 else "-service"))
            reason = {401: "auth", 403: "denied", 404: "missing", 413: "size", 415: "media"}
            raise _Stop(stage + "-" + reason.get(status, "redirect" if 300 <= status < 400 else "status"))
        data = response.read(LIMIT + 1) if method == "GET" and status == 200 else b""
        _require(len(data) <= LIMIT, "response")
        return status, response.getheader("Docker-Content-Digest"), response.getheader("Location"), data
    except (OSError, client.HTTPException):
        raise _Again(stage + "-transport") from None
    finally:
        conn.close()


def _token(token, repo):
    basic = base64.b64encode(("oauth2accesstoken:" + token).encode("ascii")).decode("ascii")
    path = "/v2/token?" + urlencode({"service": HOST, "scope": "repository:" + repo + ":pull,push"})
    data = _http("GET", path, "Basic " + basic, "login", (200,))[3]
    doc = json.loads(data)
    bearer = doc.get("token") or doc.get("access_token")
    _require(isinstance(bearer, str) and re.fullmatch(r"[!-~]{1,16384}", bearer), "login-token")
    return bearer


def _upload_path(location, prefix, digest):
    # Keep the server's opaque query string byte-for-byte. Never follow a redirect.
    _require(location and re.fullmatch(r"[!-~]{1,16384}", location) and "#" not in location
             and not location.startswith("//") and "\\" not in location, "location")
    original = urlsplit(location)
    _require(not original.scheme or original.scheme=="https" and original.netloc, "location")
    # A session URL is not necessarily under /v2/.../blobs/uploads/. In
    # particular GAR can return an opaque /artifacts-uploads/ session.
    for part in (original.path, unquote(original.path), unquote(unquote(original.path))):
        _require(not {".",".."}.intersection(part.split("/")) and "\\" not in part
                 and not re.search(r"[\x00-\x1f\x7f]",part), "location")
    parts = urlsplit(urljoin("https://"+HOST+prefix,location))
    _require(parts.scheme=="https" and parts.netloc in (HOST,HOST+":443"),"location")
    path = parts.path
    _require(path.startswith(prefix) or path==prefix.rstrip("/") or path.startswith("/artifacts-uploads/")
             or path=="/artifacts-uploads" and parts.query,"location")
    values = [value for key,value in parse_qsl(parts.query,keep_blank_values=True)
              if key.lower()=="digest"]
    _require(not values or values==[digest],"location")
    if values:
        return path+"?"+parts.query
    return path+"?"+(parts.query+"&" if parts.query else "")+urlencode({"digest":digest})


def _blob(root, auth, stream, media):
    digest = "sha256:" + _hash_stream(stream)
    size = stream.tell()
    prefix = root + "/blobs/uploads/"

    def present():
        status, found, _, _ = _http("HEAD", root + "/blobs/" + digest, auth, "probe", (200, 404))
        if status == 404:
            return False
        _require(found in (None,digest), "blob-conflict")
        return True

    def send():
        if present():
            return
        location = _http("POST", prefix, auth, "start", (202,))[2]
        path = _upload_path(location, prefix, digest)
        stream.seek(0)
        found = _http("PUT", path, auth, "blob", (201,), stream, size)[1]
        _require(found is None or found == digest, "blob-conflict")
        if not found and not present():
            raise _Again("blob-missing")

    # On an ambiguous PUT result always recheck the exact digest before retrying.
    _retry(send)
    return {"mediaType": media, "size": size, "digest": digest}


def _manifest(root, auth, config, layers):
    payload = json.dumps(dict(schemaVersion=2, mediaType=MANIFEST, config=config, layers=layers),
                         separators=(",", ":")).encode()
    digest = "sha256:" + sha256(payload).hexdigest()
    path = root + "/manifests/once"

    def present():
        status, found, _, data = _http("GET", path, auth, "manifest", (200, 404))
        if status == 404:
            return False
        _require(found in (None, digest) and sha256(data).digest() == sha256(payload).digest(), "tag-conflict")
        return True

    def send():
        if present():
            return
        found = _http("PUT", path, auth, "manifest", (201,), payload, len(payload), MANIFEST)[1]
        _require(found in (None, digest), "tag-conflict")
        if not present():
            raise _Again("manifest-missing")

    _retry(send)
    return digest


def _hash_stream(stream, copy=None):
    h = sha256()
    while block := stream.read(1024 * 1024):
        h.update(block)
        if copy is not None:
            copy.write(block)
    return h.hexdigest()


def _member(archive, name, small=False):
    # No extraction to the filesystem, symlink traversal or archive-selected URLs.
    member = archive.getmember(name)
    _require(member.isfile() and (not small or member.size <= LIMIT), "archive-member")
    return archive.extractfile(member)


def _layer(archive, name, diff, root, auth):
    with _member(archive, name) as layer, tempfile.TemporaryFile() as payload:
        signature = layer.read(4)
        layer.seek(0)
        if signature.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=layer, mode="rb") as raw:
                actual = _hash_stream(raw)
            layer.seek(0)
            _hash_stream(layer, payload)
        else:
            _require(signature != b"\x28\xb5\x2f\xfd", "archive-compression")
            # Stable gzip output lets another attempt reuse committed layers.
            with gzip.GzipFile(filename="", fileobj=payload, mode="wb", compresslevel=3, mtime=0) as gz:
                actual = _hash_stream(layer, gz)
        _require("sha256:" + actual == diff, "layer-digest")
        payload.seek(0)
        return _blob(root, auth, payload, LAYER)


def _publish(archive, tag, token, repo):
    with _member(archive, "manifest.json", small=True) as src:
        rows = [r for r in json.load(src) if tag in (r.get("RepoTags") or [])]
    _require(len(rows) == 1, "archive-tag")
    row = rows[0]
    with _member(archive, row["Config"], small=True) as src:
        config = src.read()
    key = sha256(config).hexdigest()
    _require(row["Config"] in (key + ".json", "blobs/sha256/" + key), "config-digest")
    doc = json.loads(config)
    _require(doc["os"] == "linux" and doc["architecture"] == "amd64", "platform")
    diffs = doc["rootfs"]["diff_ids"]
    _require(doc["rootfs"]["type"] == "layers" and len(diffs) == len(row["Layers"]) > 0, "archive-layers")
    root = "/v2/" + repo
    auth = "Bearer " + _retry(lambda: _token(token, repo))
    descriptor = _blob(root, auth, io.BytesIO(config), CONFIG)
    layers = [_layer(archive, name, diff, root, auth) for name, diff in zip(row["Layers"], diffs)]
    return _manifest(root, auth, descriptor, layers)


def publish(project, image, token):
    """Return a verified sha256 digest. The caller owns the repository and its cleanup."""
    try:
        _require(re.fullmatch(r"emlis-prod-[a-f0-9]{16}", project) and
                 re.fullmatch(re.escape(HOST + "/" + project) + r"/emlis-measure-m[a-f0-9]{14}/trial", image),
                 "scope")
        _require(re.fullmatch(r"[!-~]{20,8192}", token), "credential")
        tag = image + ":once"
        with tempfile.TemporaryDirectory(prefix="emlis-save-") as directory:
            path = directory + "/trial.tar"
            result = subprocess.run(["docker", "image", "save", "--output", path, tag], timeout=600,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _require(result.returncode == 0, "save")
            with tarfile.open(path, mode="r:") as archive:
                return _publish(archive, tag, token, image.split("/", 1)[1])
    except _Stop as exc:
        raise RuntimeError("measure-direct-" + str(exc)) from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("measure-direct-save-timeout") from None
    except OSError as exc:
        raise RuntimeError("measure-direct-space" if exc.errno == 28 else "measure-direct-io") from None
    except Exception:
        raise RuntimeError("measure-direct-archive") from None
