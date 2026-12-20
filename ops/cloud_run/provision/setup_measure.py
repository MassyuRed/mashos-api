"""Pinned synthetic first-reply measurement. Run only from a personal Cloud Shell."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

FILES = {
    "access/bootstrap.py": "f02980b6d673d42d6213c41aee03c72f78cf896a416e0ecd6969631312750620",
    "access/project.py": "669c7bb5fcb53fecc21903f113ac0eb833a128331f8692eae68efe6ece783ec8",
    "provision/first.py": "d65048e26d73c9fcf9e8c45da308b5d88ebd7e7a940feb13a9f45fee1072af38",
    "provision/first.json": "ee7ea648e347aadf8392ccb1dcb7146b138a73bc54a519f9d7412d7c391248a3",
    "provision/offline.py": "f8909c944e91407b69b80a615881edfad1065c9088aa1352cbc290a534754803",
    "provision/create.py": "7fe1576cced7069db5899a7ecad7aec627011b42567b0617818140c1fba048bd",
    "provision/import_secrets.py": "b90c58036ffd224c55f87cdad3d696f51cdec6d1a06dbab6b46207da024250eb",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "d9aee64be764025776addd367bcf2b85b98a79b241622e5c5aa978c009d0c4e8",
    "provision/activate.py": "5b7310556bb4a5309d34ee2a7e7653f42702758ba6365f10d4dd73e5f86552c9",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/from_render.py": "8f0345cc5e514ab30c9a7c55267e7a8fb771d40997a90b6a85c05127dd9115bf",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_tokyo.py": "f4cf30f1b7c33fb386a06bf2fd333d32179f77d8e82dcfdf48ef8e6272c7198b",
    "provision/private_images.json": "170a77817e4957ac242f41a577af55599bb9c48715af91062dc152b87b99d226",
    "live/measure/entry.py": "270620af1b7315193413a66240cb28e449bcc7e2fbd648559600ff2a08c0f5cf",
    "live/measure/trial.py": "db201666062462cfd9096d900df1a45c2b9249742a60eb38372888483734d9d3",
    "live/measure/database.py": "226ac42e1ebf7f55ed0568ef53607d5ffa3701d80d1ecf401146ab2d2d704b4b",
    "live/measure/images.py": "1987cefbfd8a66580cf9521253440a0f4166e93d77b94b305a14e6ce1b5156db",
    "live/measure/schema.json": "bff3d862ca5959c88cd8b9f1daabe8339a5d9a65af05cd262bfd39bce4e99ba2",
    "live/measure/Dockerfile": "6e21e81322b0e489b1c16db869df854aaecff90729ed933856f7f94bb688f18e",
    "provision/measure_login.py": "dbee903e781ed10ccc416ba7b234dbae708d8b6c86bf252b4a400408081d04c3",
    "provision/finish_upload.py": "8cb5a8287fdfd153cc858e10120cc7ad8077cab2a47970c8df51ef41f64c5750",
    "live/measure/monolithic.py": "16f032fa4d18639687667bf7b1388ac4d42383be30ea2342f50bfbcf27eaeb23",
    "live/measure/cmee.py": "99092fa2b1e1dc2af209fcb8cc043bd708226baa366a626d17016cab8c476732",
    "live/measure/split.py": "1fac7b0ad5a5fe755ce5aa80d1aefd8264d1040c2f328078391aa4c4f5e2dcfa"
}

def main():
    revision, *extra = sys.argv[1:]
    cmee = extra == ["--cmee"]
    if cmee:
        extra = []
    if extra and (len(extra) != 1 or not re.fullmatch("m[a-f0-9]{14}",extra[0]) or
                  hashlib.sha256(extra[0].encode()).hexdigest() !=
                  "a15433e0d4d73829a83935780b310c525566f7d3748aaafe493af22ad1b35308"):
        raise SystemExit("Emlis-STOP interruption")
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise SystemExit("Emlis-STOP revision")
    root = "https://raw.githubusercontent.com/MassyuRed/mashos-api/" + revision + "/ops/cloud_run/"
    with tempfile.TemporaryDirectory() as workspace:
        for name, expected in FILES.items():
            output = Path(workspace) / name
            output.parent.mkdir(exist_ok=True, parents=True)
            subprocess.run(["curl", "-q", "-fsS", "--proto", "=https", "--retry", "2", "--max-time", "60",
                            "-o", str(output), root + name], check=True)
            if hashlib.sha256(output.read_bytes()).hexdigest() != expected:
                raise SystemExit("Emlis-STOP source")
        command = [sys.executable, "-IB", str(Path(workspace) / "provision/measure_tokyo.py"),
                   "--apply", "--registered-only"]
        if cmee:
            command.append("--cmee")
        if extra:
            command.extend(["--after-create",extra[0]])
        raise SystemExit(subprocess.call(command))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Exception):
        raise SystemExit("Emlis-STOP setup")
