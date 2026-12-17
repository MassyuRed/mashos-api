"""No Docker daemon, Google credentials, registry, network, or generated schema required."""
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

try:
    from . import images
except ImportError:
    import images


PROJECT = "emlis-prod-" + 16 * "a"
STAMP = "1234efab"
REPO = "emlis-measure-" + STAMP
PATH = f"projects/{PROJECT}/locations/{images.REGION}/repositories/{REPO}"
IMAGE = f"{images.HOST}/{PROJECT}/{REPO}/trial"
PIN = IMAGE + "@sha256:" + 64 * "1"


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in (*images.FILES, "unrelated.py", "secrets.txt"):
            (self.root / name).write_text(name)
        self.enterContext(patch.object(images, "HERE", self.root))
        self.run_mock = self.enterContext(patch("subprocess.run", side_effect=self.command))
        self.repo, self.packages = [], []
        self.commands = []
        self.fail = ""
        self.refs = [PIN]
        self.enterContext(patch("time.sleep"))
        self.transport = False
        self.pushfail = False

    def command(self, cmd, *, stdin, capture_output, env, timeout):
        self.assertTrue(capture_output and timeout > 0)
        self.commands.append(cmd)
        out = b""
        if cmd[0] == "docker":
            self.config = Path(env["DOCKER_CONFIG"])
            if cmd[1] in ("push","buildx"):
                self.pushconfig=self.config
                self.assertEqual(self.config.parent,Path("/dev/shm"))
                cfg=self.config / "config.json"
                self.assertEqual(cfg.stat().st_mode & 0o777,0o600)
                obj = json.loads(cfg.read_text())
                self.assertNotIn("credHelpers",obj)
                self.assertEqual(set(obj["auths"]),{images.HOST})
                self.assertNotIn("fixture-not-a-credential",str(cmd))
            else:
                self.assertEqual(json.loads((self.config / "config.json").read_text()),
                                 {"credHelpers": {images.HOST: "gcloud"}})
            if cmd[1] in ("build", "buildx"):
                context = Path(cmd[-1])
                self.assertEqual({f.name for f in context.iterdir()}, set(images.FILES))
                registry = f"{images.HOST}/{PROJECT}/emlis-production"
                self.assertCountEqual([cmd[i+1] for i, arg in enumerate(cmd) if arg == "--build-arg"],
                                      [f"API_IMAGE={registry}/emlis-api@{images.API_DIGEST}",
                                       f"WORKER_IMAGE={registry}/emlis-worker@{images.WORKER_DIGEST}"])
            if cmd[1] == "run":
                self.assertIn("--network=none", cmd)
                self.assertIn("--read-only", cmd)
                self.assertNotIn("--live", cmd)
                out = b'EMLIS_MEASURE_OFFLINE {"ok":true,"rows":[]}\n'
            elif cmd[1] == "push":
                out=("once: digest: "+PIN.split("@")[1]+" size: 2026").encode()
                if self.transport:
                    return CompletedProcess(cmd,1,b"",b"connection reset by peer")
                if self.pushfail:
                    return CompletedProcess(cmd,1,b"",b"401 Unauthorized sensitive text")
            elif cmd[1] == "buildx":
                self.assertIn("--push",cmd)
                self.assertIn("--provenance=false",cmd)
                if self.fail=="push":
                    return CompletedProcess(cmd,1,b"",b"403 denied sensitive text")
                Path(cmd[cmd.index("--metadata-file")+1]).write_text(
                    json.dumps({"containerimage.digest":PIN.split("@")[1]}))
            elif cmd[1] != "build":
                self.assertTrue(cmd[1] == "pull" or cmd[1:3] == ["image", "rm"])
            self.assertTrue(IMAGE+":once" in cmd or PIN in cmd)
            if cmd[1] == self.fail:
                return CompletedProcess(cmd, 1, b"private", b"private")
        elif cmd[1]=="auth":
            self.assertEqual(cmd[2],"print-access-token")
            out=b"fixture-not-a-credential"
        elif cmd[2:5]==["docker","images","describe"]:
            self.assertEqual(cmd[5],IMAGE+":once")
            out=self.refs[0].split("@")[1].encode()
        else:
            self.assertEqual(cmd[:2], ["gcloud", "artifacts"])
            self.assertIn("--project=" + PROJECT, cmd)
            self.assertIn("--location=asia-northeast1", cmd)
            if cmd[2:4] == ["packages", "list"]:
                self.assertIn("--repository=" + REPO, cmd)
                out = json.dumps(self.packages).encode()
            elif cmd[2:4] == ["repositories", "list"]:
                out = json.dumps(self.repo).encode()
            elif cmd[2:5] == ["repositories", "create", REPO]:
                self.assertIn("--labels=emlis-measure=" + STAMP, cmd)
                self.assertIn("--description=" + images.MARK, cmd)
                self.repo.append(dict(name=PATH, format="DOCKER", description=images.MARK,
                                      labels={"emlis-measure": STAMP}))
            else:
                self.assertEqual(cmd[2:5], ["repositories", "delete", REPO])
                self.repo.clear()
        return CompletedProcess(cmd, 0, out, b"")

    def build(self):
        return images.build(PROJECT, STAMP, images.API_DIGEST, before_upload=lambda:None)

    def test_source_digest(self):
        pin = Path(__file__).resolve().parents[2] / "provision/private_images.json"
        current = json.loads(pin.read_text())
        self.assertEqual(images.API_DIGEST, current["api"])
        self.assertEqual(images.WORKER_DIGEST, current["worker"])

    def test_missing_split_module_stops_before_registry_access(self):
        (self.root / "split.py").unlink()
        self.assertRaisesRegex(RuntimeError, "measure-build-context", self.build)
        self.run_mock.assert_not_called()

    def test_build_and_cleanup(self):
        self.assertEqual(self.build(), PIN)
        self.assertFalse(self.config.exists())
        self.assertEqual(self.commands[-1], ["docker", "image", "rm", IMAGE + ":once"])
        self.packages = [dict(name=PATH + "/packages/trial")]
        images.cleanup(PROJECT, STAMP)
        images.cleanup(PROJECT, STAMP)
        self.assertEqual(sum("delete" in cmd for cmd in self.commands), 1)

    def test_fail_before_commands(self):
        for project, stamp in (("other", STAMP), (PROJECT, "../production"), (PROJECT, "x" * 40)):
            self.assertRaises(RuntimeError, images.cleanup, project, stamp)
        self.assertRaises(RuntimeError, images.build, PROJECT, STAMP, "sha256:" + 64 * "0", before_upload=lambda:None)
        (self.root / "entry.py").unlink()
        (self.root / "entry.py").symlink_to(self.root / "secrets.txt")
        self.assertRaises(RuntimeError, self.build)
        self.run_mock.assert_not_called()

    def test_reject_other_repository_and_other_package(self):
        self.build()
        self.assertRaisesRegex(RuntimeError, "repository-exists", self.build)
        self.packages = [dict(name=PATH + "/packages/other")]
        self.assertRaisesRegex(RuntimeError, "unexpected-package", images.cleanup, PROJECT, STAMP)
        self.repo[0]["labels"].clear()
        self.assertRaisesRegex(RuntimeError, "repository-identity", images.cleanup, PROJECT, STAMP)
        self.assertFalse(any("delete" in cmd for cmd in self.commands))

    def test_offline_failure_no_push(self):
        self.fail = "run"
        self.assertRaisesRegex(RuntimeError, "^measure-self-test$", self.build)
        self.assertFalse(any("push" in cmd or "create" in cmd for cmd in self.commands))
        self.assertFalse(self.config.exists())

    def test_cancel_while_waiting_for_credentials(self):
        def pause():
            self.assertFalse(self.repo)
            self.assertTrue(any(cmd[1]=="run" for cmd in self.commands))
            raise KeyboardInterrupt
        self.assertRaises(KeyboardInterrupt,images.build,PROJECT,STAMP,images.API_DIGEST,before_upload=pause)
        self.assertFalse(any("create" in cmd or "push" in cmd or "delete" in cmd for cmd in self.commands))
        self.assertFalse(self.config.exists())

    def test_direct_is_first_for_registered(self):
        with patch.object(images,"_serial",return_value=PIN.split("@")[1]) as direct:
            ref=images.build(PROJECT,STAMP,images.API_DIGEST,before_upload=lambda:None,serial_first=True)
        self.assertEqual(ref,PIN)
        direct.assert_called_once_with(PROJECT,IMAGE)
        self.assertFalse(any(cmd[1] in {"push","buildx"} for cmd in self.commands))
        self.assertTrue(any(cmd[1]=="pull" and cmd[2]==PIN for cmd in self.commands))

    def test_serial_conflict_does_not_overwrite(self):
        with patch.object(images,"_serial",side_effect=RuntimeError("measure-direct-tag-conflict")):
            with self.assertRaisesRegex(RuntimeError,"tag-conflict"):
                images.build(PROJECT,STAMP,images.API_DIGEST,before_upload=lambda:None,serial_first=True)
        self.assertFalse(any(cmd[1] in {"push","buildx"} for cmd in self.commands))

    def test_transport_serial(self):
        self.transport=True
        with patch.object(images,"_serial",return_value=PIN.split("@")[1]) as serial:
            self.assertEqual(self.build(),PIN)
        serial.assert_called_once_with(PROJECT,IMAGE)
        self.assertFalse(any(cmd[1]=="buildx" for cmd in self.commands))
        self.assertEqual(sum(cmd[1]=="run" for cmd in self.commands),2)

    def test_ambiguous_serial_digest(self):
        self.transport=True
        with patch.object(images,"_serial",return_value="sha256:"+"a"*64):
            self.assertRaisesRegex(RuntimeError,"digest-conflict",self.build)
        self.assertFalse(any(cmd[1]=="buildx" for cmd in self.commands))

    def test_transport_alternate(self):
        self.transport=True
        with patch.object(images,"_serial",side_effect=RuntimeError("measure-serial-transport")):
            self.assertEqual(self.build(),PIN)
        self.assertTrue(any(cmd[1]=="buildx" for cmd in self.commands))

    def test_partial_push_can_be_cleaned(self):
        self.fail = "push"
        self.assertRaisesRegex(RuntimeError, "^measure-push-publish-denied$", self.build)
        images.cleanup(PROJECT, STAMP)
        self.assertFalse(self.repo)

    def test_fallback_pulls_by_digest_and_rechecks(self):
        self.pushfail=True
        self.assertEqual(self.build(), PIN)
        self.assertFalse(self.pushconfig.exists())
        self.assertEqual(sum(cmd[1]=="run" for cmd in self.commands),2)
        self.assertTrue(any(cmd[1]=="buildx" for cmd in self.commands))
        self.assertTrue(any(cmd[1]=="pull" and cmd[2]==PIN for cmd in self.commands))

    def test_wrong_output_digest(self):
        self.refs = [PIN[:-1]+"2"]
        self.assertRaisesRegex(RuntimeError, "measure-digest", self.build)


if __name__ == "__main__":
    unittest.main()
