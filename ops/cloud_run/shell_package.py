"""Assemble a private Cloud Shell ZIP for the first Emlis checks. Use an external output path."""
import argparse
import io
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
P = runpy.run_path(str(HERE / "sandbox_package.py"))
ROLES = runpy.run_path(str(HERE / "shell_probe.py"))["ROLES"]


def add(z, name, data):
    info = zipfile.ZipInfo(name)
    info.external_attr = 0o100400 << 16
    z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=5)


def race():
    files = {f:(HERE / "tests" / f).read_bytes() for f in ("test_claim_race.py","test_queue_pressure.py","recovery_model.sql")}
    files["Dockerfile"] = (HERE / "Dockerfile.race").read_bytes()
    data = io.BytesIO()
    P["write_tar"](files, data)
    return data.getvalue()


def package(out):
    if out.suffix != ".zip" or out.resolve().is_relative_to(HERE.parents[1]):
        raise ValueError("Use a new .zip outside the repository")
    with TemporaryDirectory(prefix="emlis-shell-") as tmp:
        root = Path(tmp)
        pins = {}
        with zipfile.ZipFile(root / "payload", "x") as z:
            add(z, "__main__.py", (HERE / "shell_probe.py").read_bytes())
            for role in ROLES:
                if role == "db":
                    data = race()
                else:
                    tar = root / (role + ".tar")
                    P["make"](role, tar, HERE.parents[1])
                    data = tar.read_bytes()
                pins[role] = P["digest"](data)
                add(z, role + ".tar", data)
            add(z, "inputs.json", json.dumps(pins, sort_keys=True).encode())
        archive = (root / "payload").read_bytes()
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            if z.testzip() is not None:
                raise ValueError("Corrupt ZIP")
        with out.open("xb") as stream:
            out.chmod(0o600)
            stream.write(archive)
        return P["digest"](archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(package(parser.parse_args().output))
