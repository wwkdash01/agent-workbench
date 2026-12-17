"""One trusted deployment file. Browser values never select the trust domain."""

import json
import os
import re
from pathlib import Path

from .identity import Settings


def load(config=None):
    bundle = os.environ.get("WORKBENCH_CONFIG")
    if bundle and config is None:
        data = json.loads(Path(bundle).read_text())
        identity = data["identity"]
        config = Settings(
            *(identity[key] for key in ("site", "issuer", "group", "client", "reader")),
            *(
                Path(identity[key]).read_text().strip()
                for key in ("secret_file", "read_secret_file", "dsn_file")
            ),
        )
        runtime = data.get("runtime") or {}
        if runtime and ("app_token" in runtime["dios"] or not runtime["dios"].get("app_token_file")):
            raise ValueError("Mount a separate DiOS token file")
        checks = data.get("diagnostics") or {}
    else:
        config = config or Settings.load()
        path = os.environ.get("WORKBENCH_RUNTIME_CONFIG")
        runtime = json.loads(Path(path).read_text()) if path else {}
        checks = {k: os.environ.get("WORKBENCH_CHECK_" + k.upper()) for k in ("group", "employee", "sample")}
    if checks.get("employee") and not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", checks["employee"]):
        raise ValueError("Use a single employee identifier")
    return config, runtime, checks
