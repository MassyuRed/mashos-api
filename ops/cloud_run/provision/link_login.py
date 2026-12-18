"""Later owner-approved connection of all four roles. Not part of the AI trial.

This module does not provide a command to initiate an import. Only link_private
can choose this source after the project, route and closed state are verified.
"""
import hashlib
from pathlib import Path
import re
import runpy
from urllib.parse import urlencode

CLI = runpy.run_path(str(Path(__file__).with_name("measure_login.py")))
B, require = CLI["B"], CLI["require"]
PINS = {
    "api": "25cb5f81cf5a6030a93004ed468e29418ba36395bc06e0cb1c9a76e0b3b1f2bf",
    "worker": "cbe42fa22c68131fe82001632475040e71a756c1e33acad5253e7b6ab21bfe3e",
    "push": "56fb02405a8e9a59747aa28513932f0dbeb37c0771288bc472e0667e3dd79df3",
    "daily": "0f16a2520c837b4852d7569ccee1403ddd9e658c45e8eab5080b9b417df9cd02"
}


def service_reader(read, overrides, *, stage=False):
    """Accept only the direct, single-use reads used by from_render.collect."""
    require(set(overrides) in ({B["API"],B["CORS"]},{B["API"],B["CORS"],B["AUDIENCE"]}),
            "source-overrides")
    queries = {"?"+urlencode({"name":n,"type":t,"includePreviews":"false","limit":"2"}):role
               for role,(n,t) in B["SERVICES"].items()}
    allowed = B["CONFIG"]["selected"](source=True) if stage else B["CONFIG"]["SOURCE_ALLOWED"]
    keys, files = {}, set()

    def get(path):
        if path in queries:
            role = queries.pop(path)
            rows = read(path)
            require(isinstance(rows,list) and len(rows)==1,"render-match-"+role)
            service = rows[0]["service"]
            sid = service["id"]
            identity = service["ownerId"]+":"+sid
            require(hashlib.sha256(identity.encode()).hexdigest()==PINS[role],"source-identity-"+role)
            for key in allowed[role]:
                if key not in (B["BYPASS"], B["BYPASS_USERS"]) and (role != "api" or key not in overrides):
                    keys[f"/{sid}/env-vars/{key}"] = (sid,key)
            return rows
        require(not queries,"source-discovery")
        if path in files:
            files.remove(path)
            return read(path)
        require(path in keys,"source-scope")
        sid,key = keys.pop(path)
        row = read(path)
        if key in B["FILES"]:
            require(row.get("key")==key and type(row.get("value")) is str,"source-file")
            filename = re.fullmatch(r"(?:/etc/secrets/)?([a-zA-Z0-9_][a-zA-Z0-9_.-]{0,254})",row["value"])
            require(filename,"source-file")
            files.add(f"/{sid}/secret-files/{filename[1]}")
        return row
    return get


def collect(overrides, *, stage=False):
    # The context manager checks server-side revocation before returning.
    with CLI["owner_session"](lambda read:service_reader(read,overrides,stage=stage)) as get:
        return B["collect"](get,overrides,stage=stage)
