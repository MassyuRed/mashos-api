"""Private first installation for deployment verification, with no real app settings."""
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
P = runpy.run_path(str(HERE / "create.py"))
require = P["require"]


def config(project, number):
    require(re.fullmatch("emlis-prod-[a-f0-9]{16}", project)
            and re.fullmatch("[1-9][0-9]{4,19}", number), "target")
    return {"project": project, "number": number, "secrets": {role: {} for role in P["KINDS"]}}


def plan(project, number, digests):
    config(project, number)
    require(set(digests) == set(P["KINDS"]) and len(set(digests.values())) == 4
            and all(re.fullmatch("sha256:[a-f0-9]{64}", d) and d != "sha256:" + "0"*64
                    for d in digests.values()), "image-set")
    specs = {}
    for role, digest in digests.items():
        spec = P["resource"](project, role, digest, {})
        task = spec["template"]
        container, = task.get("template", task)["containers"]
        # .invalid is reserved. There is no outbound production dependency or
        # Google Secret Manager mapping in this revision, even if run by mistake.
        placeholder = {"SUPABASE_URL": "https://offline.invalid",
                       "SUPABASE_SERVICE_ROLE_KEY": "offline-no-key"}
        if role == "api":
            placeholder.update(MYMODEL_CORS_ORIGINS="https://web.invalid",
                               COCOLON_IAP_PUBLIC_API_BASE_URL="https://api.invalid")
        container["env"].extend({"name": k, "value": v} for k, v in placeholder.items())
        specs[role] = spec
    return specs
