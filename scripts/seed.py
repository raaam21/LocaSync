"""Create a demo project, sync examples/en.json, wait for the job.

usage: python scripts/seed.py [base_url] [api_key]
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
KEY = sys.argv[2] if len(sys.argv) > 2 else "change-me"


def call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-API-Key": KEY, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


try:
    call(
        "POST",
        "/projects",
        {
            "slug": "demo",
            "target_locales": ["fr", "de", "ja"],
            "app_context": "A team collaboration SaaS app. Friendly, concise tone.",
            "glossary": ["LocaSync", "Pro"],
        },
    )
except urllib.error.HTTPError as e:
    if e.code != 409:  # already exists is fine
        raise

source = json.loads((Path(__file__).parent.parent / "examples/en.json").read_text())
job = call("POST", "/projects/demo/sync", source)
while job["status"] in ("queued", "running"):
    time.sleep(1)
    job = call("GET", f"/jobs/{job['id']}")
print(json.dumps(job, indent=2))
print(f"\nUI: {BASE}/ui/projects/demo  (Basic auth, any user, password = API key)")
