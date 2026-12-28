"""Create (or update) the AZADRAH web service on Render from a git repository.

    RENDER_API_KEY=rnd_xxx python deploy/deploy_render.py --repo <public git url>

Everything the shop needs is set as environment variables on the service, so no
dashboard clicking is required after the account exists.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

API = "https://api.render.com/v1"


def call(method: str, path: str, key: str, payload: dict | None = None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(f"{API}{path}", data=body, method=method,
                                     headers={"Authorization": f"Bearer {key}",
                                              "Content-Type": "application/json",
                                              "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:500].decode("utf-8", "ignore")
        raise SystemExit(f"render: HTTP {exc.code} on {method} {path}: {detail}")


def owners(key: str) -> list[str]:
    data = call("GET", "/owners?limit=20", key)
    return [item["owner"]["id"] for item in data]


def find_service(key: str, name: str) -> dict | None:
    data = call("GET", "/services?limit=100", key)
    for item in data:
        service = item.get("service", item)
        if service.get("name") == name:
            return service
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True, help="public git URL of the project")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--name", default="azadrah")
    parser.add_argument("--region", default="frankfurt")
    parser.add_argument("--plan", default="free")
    parser.add_argument("--env-file", default=str(pathlib.Path(__file__).resolve().parent.parent / ".env.render"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    key = os.getenv("RENDER_API_KEY", "").strip()
    if not key:
        raise SystemExit("render: RENDER_API_KEY is required")

    env: dict[str, str] = {"AZD_ENV": "production",
                           "AZD_BACKUP_REPO": os.getenv("AZD_BACKUP_REPO", "Tp11zz/azadrah-data")}
    env_path = pathlib.Path(args.env_file)
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                env[name.strip()] = value.strip()
    # fall back to the secrets this machine already holds, so nothing is retyped
    home = pathlib.Path.home()
    if "AZD_OWNER_KEY" not in env and (home / ".azadrah-owner-key").exists():
        env["AZD_OWNER_KEY"] = (home / ".azadrah-owner-key").read_text().strip()
    if "HF_TOKEN" not in env and (home / ".hf-token").exists():
        env["HF_TOKEN"] = (home / ".hf-token").read_text().strip()
    env.setdefault("AZD_SECRET_KEY", __import__("secrets").token_hex(32))
    for line in (pathlib.Path(__file__).resolve().parent.parent / ".env").read_text(
            encoding="utf-8").splitlines() if (
                pathlib.Path(__file__).resolve().parent.parent / ".env").exists() else []:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            if name.strip().startswith("AZD_") and name.strip() not in env:
                env[name.strip()] = value.strip()

    payload = {
        "type": "web_service",
        "name": args.name,
        "ownerId": "<owner>" if args.dry_run else owners(key)[0],
        "repo": args.repo,
        "branch": args.branch,
        "autoDeploy": "yes",
        "serviceDetails": {
            "env": "docker",
            "plan": args.plan,
            "region": args.region,
            "healthCheckPath": "/api/health",
            "envSpecificDetails": {"dockerfilePath": "./Dockerfile",
                                   "dockerContext": "."},
            "envVars": [{"key": k, "value": v} for k, v in sorted(env.items())
                        if k not in {"AZD_OWNER_KEY", "AZD_SECRET_KEY", "HF_TOKEN"}],
        },
    }
    secrets = [{"key": k, "value": env[k]} for k in
               ("AZD_OWNER_KEY", "AZD_SECRET_KEY", "HF_TOKEN") if k in env]

    if args.dry_run:
        print(json.dumps({"service": payload, "envVars": len(payload["serviceDetails"]["envVars"]),
                          "secrets": [s["key"] for s in secrets]}, ensure_ascii=False, indent=1))
        return 0

    existing = find_service(key, args.name)
    if existing:
        service_id = existing["id"]
        print(f"render: service exists ({service_id}) — updating settings")
        call("PATCH", f"/services/{service_id}", key, {
            "serviceDetails": payload["serviceDetails"], "repo": args.repo,
            "branch": args.branch, "autoDeploy": "yes"})
    else:
        service = call("POST", "/services", key, payload)
        service_id = service["service"]["id"]
        print(f"render: created service {service_id}")

    for secret in secrets:
        try:
            call("PUT", f"/services/{service_id}/env-vars/{secret['key']}", key,
                 {"value": secret["value"]})
            print(f"render: env {secret['key']} set")
        except SystemExit as exc:
            print(str(exc))
        except Exception as exc:            # noqa: BLE001
            print(f"render: env {secret['key']} failed ({type(exc).__name__})")

    call("POST", f"/services/{service_id}/deploys", key, {"clearCache": "do_not_clear"})
    detail = call("GET", f"/services/{service_id}", key)
    service = detail.get("service", detail)
    url = (service.get("serviceDetails") or {}).get("url") or f"https://{args.name}.onrender.com"
    print(f"render: deploying — live soon at {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
