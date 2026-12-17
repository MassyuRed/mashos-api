"""Admin-only attachment of imported references to four closed resources. Offline by default."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
A = runpy.run_path(str(HERE / "activate.py"))
P, R, require = A["P"], A["R"], A["require"]


def plans(config, images):
    real = P["plan"](config, images)
    offline = runpy.run_path(str(HERE / "offline.py"))["plan"]
    initial = offline(config["project"], config["number"], images)
    for role in P["KINDS"]:
        container = R["container"](role, initial[role])
        require(not R["unit"](role, initial[role]).get("volumes")
                and not container.get("volumeMounts")
                and not any("valueSource" in v for v in container["env"]), "initial-references")
        # Only environment and mounted secret files may differ.
        require(with_refs(role, initial[role], real[role]) == real[role], role + "-initial-drift")
    return initial, real


def with_refs(role, source, target):
    updated = deepcopy(source)
    unit = R["unit"](role, updated)
    template = R["unit"](role, target)
    unit["containers"][0]["env"] = deepcopy(template["containers"][0]["env"])
    if "volumes" in template:
        unit["volumes"] = deepcopy(template["volumes"])
        unit["containers"][0]["volumeMounts"] = deepcopy(template["containers"][0]["volumeMounts"])
    return updated


def preflight(query, config, initial, real):
    # Accept a completed role on restart, never a partial or arbitrary environment.
    expected, pending = {}, []
    for role in P["KINDS"]:
        doc = query(A["endpoint"](config, role))
        require(doc is not None, role + "-missing")
        require(not doc.get("startExecutionToken") and not doc.get("runExecutionToken"), "job-token")
        if any("valueSource" in v for v in R["container"](role, doc)["env"]):
            expected[role] = real[role]
        else:
            expected[role] = initial[role]
            pending.append(role)

    def read(url, body=None, optional=False):
        # Reuse provisioning checks without allowing creates or validate requests.
        require(body is None or url == P["CRM"] + "projects/" + config["number"] + ":getIamPolicy",
                "read-only")
        result = query(url, body)
        require(result is not None, "resource-missing")
        return result

    require(P["provision"](config, expected, read) == 0, "unexpected-create")
    docs = A["inspect"](query, config, expected, set())
    return docs, pending


def patch(config, role, doc, target):
    url = A["endpoint"](config, role)
    # Jobs have no update mask. Retain mutable metadata and reject execution tokens.
    image = R["container"](role, target)["image"]
    data, mask = R["patch"](role, doc, image=image)
    data = with_refs(role, data, target)
    if mask:
        mask += ",template.volumes" if "volumes" in data["template"] else ""
        url += "?updateMask=" + mask
    return url, data


def attach(query, config, images, apply=False):
    initial, real = plans(config, images)
    docs, pending = preflight(query, config, initial, real)
    if not apply or not pending:
        return pending
    changes = {role: patch(config, role, docs[role], real[role]) for role in pending}

    def send(url, body):
        op = query(url, body, "PATCH")
        P["wait"](query, op, config["project"], config["number"])

    for url, body in changes.values():
        op = query(url + ("&" if "?" in url else "?") + "validateOnly=true", body, "PATCH")
        P["validated"](op, config["project"], config["number"])
    # Apply once per role. Stop on an ambiguous response and inspect before resuming.
    for role, (url, body) in changes.items():
        before = docs[role]
        send(url, body)
        doc = query(A["endpoint"](config, role))
        require(doc["uid"] == before["uid"] and doc.get("etag")
                and doc["etag"] != before["etag"], role + "-unexpected-version")
        A["verify"](role, real[role], doc, False)
        docs[role] = doc
    after = A["inspect"](query, config, real, set())
    require(all((d["uid"], d["etag"]) == (after[r]["uid"], after[r]["etag"])
                for r, d in docs.items()), "concurrent-change")
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("refs", type=Path)
    parser.add_argument("images", type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--inspect", action="store_true")
    flags.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config, images = [json.loads(p.read_bytes(), object_pairs_hook=P["unique"]) for p in (args.refs, args.images)]
    plans(config, images)
    if not (args.inspect or args.apply):
        print("Emlis-OFFLINE no cloud access")
        return
    roles = attach(A["connect"](config), config, images, args.apply)
    print("Emlis-ATTACHED" if args.apply else "Emlis-PENDING", len(roles), *roles)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, IndexError, AttributeError,
            subprocess.SubprocessError, R["Stop"]):
        raise SystemExit("Emlis-STOP inspect before retry") from None
