"""Preserve the Render API composition. Verification imports build_app only."""
import logging
import os
from pathlib import Path
import sys


def build_app():
    source = Path(__file__).resolve().parent / "ai/services/ai_inference"
    os.chdir(source)
    sys.path.insert(0, str(source))
    from app import create_application

    logging.getLogger("httpx").setLevel(logging.WARNING)
    options = {"preview_runtime": {"ttl_seconds": 600,
                                    "renderer_version": "piece.rn_bitmap_renderer.ios.v1"}}
    for feature in ("preview", "save", "owner_read", "export", "owner_delete"):
        for switch in ("requested", "ready"):
            options[f"{feature}_{switch}"] = True
    return create_application(piece_preview_configuration=options)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(build_app(), host="0.0.0.0", port=int(os.environ["PORT"]), access_log=False)
