"""Protocol tests using in-memory responses and a synthetic docker save archive."""
import base64
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


m = runpy.run_path(str(Path(__file__).with_name("monolithic.py")))
PROJECT = "emlis-prod-" + "a" * 16
REPO = PROJECT + "/emlis-measure-m" + "b" * 14 + "/trial"
IMAGE = m["HOST"] + "/" + REPO
ROOT = "/v2/" + REPO
TOKEN = "private-cloud-token-not-for-logs"
BEARER = "private-registry-token-not-for-logs"


def digest(data):
    return "sha256:" + sha256(data).hexdigest()


def add(archive, name, data):
    member = tarfile.TarInfo(name)
    member.size = len(data)
    archive.addfile(member, io.BytesIO(data))


class Response(io.BytesIO):
    def __init__(self, status, body=b"", **headers):
        super().__init__(body)
        self.status, self.headers = status, headers

    def getheader(self, key):
        return self.headers.get(key)


class Serial(unittest.TestCase):
    def setUp(self):
        self.calls, self.blobs, self.manifest = [], {}, None
        self.trouble = ""
        self.location = ROOT + "/blobs/uploads/123?_state=a%2Fb%3D"
        self.raw = [b"first" * 1000, b"second" * 8000]
        self.saved = None
        self.enterContext(patch("subprocess.run", side_effect=self.save))
        self.enterContext(patch("time.sleep"))
        self.connect = self.enterContext(patch("http.client.HTTPSConnection", return_value=self))

    def save(self, args, **kwargs):
        self.assertEqual(args[:4], ["docker","image","save","--output"])
        self.assertEqual(args[-1], IMAGE + ":once")
        self.saved = Path(args[4])
        raw = json.dumps(dict(os="linux", architecture="amd64",
                         rootfs=dict(type="layers", diff_ids=list(map(digest, self.raw))))).encode()
        key = sha256(raw).hexdigest()
        config = key + ".json" if self.trouble == "classic" else "blobs/sha256/" + key
        with tarfile.open(self.saved, "w") as archive:
            add(archive, config, raw)
            add(archive, "one/layer.tar", b"corrupt" if self.trouble == "diff" else self.raw[0])
            add(archive, "two/layer.tar", gzip.compress(self.raw[1], mtime=0))
            row = dict(Config=config, RepoTags=[args[-1]], Layers=["one/layer.tar","two/layer.tar"])
            add(archive, "manifest.json", json.dumps([row]).encode())
        return subprocess.CompletedProcess(args, 0)

    def request(self, method, path, *, body, headers, encode_chunked):
        self.calls.append((method, path))
        self.assertIn(method, ("GET","HEAD","POST","PUT"))
        self.assertFalse(encode_chunked)
        self.assertNotIn("Transfer-Encoding", headers)
        if hasattr(body, "read"):
            body = body.read()
        if method in ("POST","PUT"):
            self.assertEqual(headers["Content-Length"], str(len(body or b"")))
        self.response = self.answer(method, path, body, headers)

    def getresponse(self):
        return self.response

    def close(self):
        pass

    def answer(self, method, path, body, headers):
        if path.startswith("/v2/token?"):
            self.assertEqual(method, "GET")
            raw = base64.b64decode(headers["Authorization"].removeprefix("Basic ")).decode()
            self.assertEqual(raw, "oauth2accesstoken:" + TOKEN)
            self.assertEqual(parse_qs(urlsplit(path).query),
                             {"service":[m["HOST"]],"scope":["repository:" + REPO + ":pull,push"]})
            if self.trouble == "redirect":
                return Response(307, Location="https://example.invalid/" + TOKEN)
            return Response(200, json.dumps({"token":BEARER}).encode())
        self.assertEqual(headers["Authorization"], "Bearer " + BEARER)
        self.assertTrue(path.startswith(ROOT + "/") or method=="PUT" and path.startswith("/artifacts-uploads/"))
        if path == ROOT + "/manifests/once":
            if method == "GET":
                if self.manifest is None:
                    return Response(404)
                return Response(200, self.manifest, **{"Docker-Content-Digest":digest(self.manifest)})
            self.assertEqual(method, "PUT")
            self.assertEqual(headers["Content-Type"], m["MANIFEST"])
            self.manifest = body
            if self.trouble == "lost-manifest":
                raise ConnectionResetError(TOKEN)
            return Response(201, **{"Docker-Content-Digest":digest(body)})
        if method == "HEAD":
            key = path.split("/")[-1]
            if key not in self.blobs:
                return Response(404)
            return Response(200, **{"Docker-Content-Digest":key if self.trouble != "mismatch" else "wrong"})
        if method == "POST":
            self.assertEqual(path, ROOT + "/blobs/uploads/")
            return Response(202, Location=self.location)
        self.assertEqual(method, "PUT")
        self.assertIn("?_state=a%2Fb%3D&digest=", path)
        key, = parse_qs(urlsplit(path).query)["digest"]
        self.assertEqual(key, digest(body))
        if self.trouble == "transport":
            raise BrokenPipeError("https://invalid/" + TOKEN)
        self.blobs[key] = body
        if self.trouble == "lost-blob":
            raise ConnectionResetError(TOKEN)
        return Response(201, **{"Docker-Content-Digest":key})

    def publish(self):
        return m["publish"](PROJECT, IMAGE, TOKEN)

    def test_roundtrip(self):
        self.assertEqual(self.publish(), digest(self.manifest))
        self.assertFalse(self.saved.exists())
        self.assertTrue(all(call.args == (m["HOST"],) for call in self.connect.call_args_list))
        doc = json.loads(self.manifest)
        self.assertEqual([gzip.decompress(self.blobs[x["digest"]]) for x in doc["layers"]], self.raw)
        self.assertEqual(len(self.blobs), 3)
        for ref in [doc["config"], *doc["layers"]]:
            self.assertEqual(ref["size"], len(self.blobs[ref["digest"]]))
        self.calls.clear()
        self.assertEqual(self.publish(), digest(self.manifest))
        self.assertFalse(any(method in ("PUT","POST") for method, _ in self.calls))

    def test_reconcile_unknown_result(self):
        for trouble in ("lost-blob","lost-manifest","classic"):
            with self.subTest(trouble=trouble):
                self.calls, self.blobs, self.manifest = [], {}, None
                self.trouble = trouble
                self.location = "https://" + m["HOST"] + ROOT + "/blobs/uploads/123?_state=a%2Fb%3D"
                self.assertEqual(self.publish(), digest(self.manifest))
                self.assertEqual(sum(method == "PUT" for method, _ in self.calls), 4)

    def test_gar_upload_sessions(self):
        for path in ("/artifacts-uploads/opaque", "/artifacts-uploads/v2/namespace/key/abc",
                     "https://"+m["HOST"]+":443/artifacts-uploads/session",
                     "https://"+m["HOST"]+"/artifacts-uploads/session","session","?"):
            with self.subTest(path=path):
                self.blobs,self.manifest={},None
                self.location=path.rstrip("?")+"?_state=a%2Fb%3D"
                self.assertEqual(self.publish(),digest(self.manifest))
                self.assertEqual(len(self.blobs),3)

    def test_existing_digest(self):
        url="/artifacts-uploads/id?opaque=xxx&digest=sha256%3A123"
        self.assertEqual(m["_upload_path"](url,ROOT+"/blobs/uploads/","sha256:123"),url)

    def test_location_scope(self):
        for location in ("https://example.invalid/upload", "//example.invalid/upload",
                         "https://other.invalid/artifacts-uploads/test",
                         "/artifacts-uploads/%252e%252e/v2/foreign","/artifacts-uploads/../v2/foreign",
                         "/artifacts-downloads/path","/v2/token","/artifacts-uploads/x%0a",
                         "https://"+m["HOST"]+":123/artifacts-uploads/path",
                         "http://" + m["HOST"] + self.location,
                         "https://" + m["HOST"] + "@example.invalid" + self.location,
                         ROOT + "/blobs/uploads/%2e%2e/foreign",
                         self.location + "&digest=other", "/v2/other/blobs/uploads/123"):
            with self.subTest(location=location):
                self.location = location
                self.assertRaisesRegex(RuntimeError, "measure-direct-location", self.publish)
        self.assertFalse(any(method == "PUT" for method, _ in self.calls))

    def test_redact_and_stop(self):
        for trouble, label in (("transport","blob-transport"), ("redirect","login-redirect"),
                               ("diff","layer-digest")):
            self.trouble = trouble
            self.assertRaisesRegex(RuntimeError, "^measure-direct-" + label + "$", self.publish)
            self.assertFalse(self.saved.exists())
        self.assertIsNone(self.manifest)

    def test_no_overwrite(self):
        self.publish()
        self.calls.clear()
        self.trouble = "mismatch"
        self.assertRaisesRegex(RuntimeError, "blob-conflict", self.publish)
        self.trouble = ""
        self.manifest = b"another image"
        self.assertRaisesRegex(RuntimeError, "tag-conflict", self.publish)
        self.assertFalse(any(method == "PUT" for method, _ in self.calls))

    def test_reject_other_scope(self):
        for image in ("other.invalid/" + REPO, IMAGE + ":once", IMAGE.replace("measure", "production")):
            self.assertRaisesRegex(RuntimeError, "scope", m["publish"], PROJECT, image, TOKEN)
        self.assertIsNone(self.saved)
        self.assertFalse(self.calls)
