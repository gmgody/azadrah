#!/usr/bin/env python3
"""Mirror this project into a GitHub/GitLab repository, then deploy it on Render.

Render only builds from GitHub, GitLab, Bitbucket or Cursor, so the code needs a
home there before the permanent service can exist. One token is enough:

    GITHUB_TOKEN=ghp_xxx python deploy/deploy_github.py --provider github
    GITLAB_TOKEN=glpat-xxx python deploy/deploy_github.py --provider gitlab

Add --render to deploy right away (uses ~/.render-api-key or RENDER_API_KEY).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "data", "__pycache__", ".pytest_cache", ".venv", "node_modules",
             "screens", ".mypy_cache", ".ruff_cache"}
SKIP_FILES = {".env"}


def _api(url: str, token: str, payload: dict | None = None, method: str = "POST",
         gitlab: bool = False) -> dict:
    headers = {"Content-Type": "application/json"}
    headers["PRIVATE-TOKEN" if gitlab else "Authorization"] = (
        token if gitlab else f"Bearer {token}")
    request = urllib.request.Request(url, method=method,
                                     data=json.dumps(payload).encode() if payload else None,
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode("utf-8", "ignore")
        raise SystemExit(f"api: HTTP {exc.code} {url}: {detail}")


def stage() -> pathlib.Path:
    """A clean copy of the project, without secrets or runtime data."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="azd-push-"))
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name in SKIP_FILES or path.suffix in {".db", ".pyc"}:
            continue
        target = work / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    (work / ".gitignore").write_text("data/\n.env\n*.db\n__pycache__/\n.venv/\n")
    return work


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=("github", "gitlab"), default="github")
    parser.add_argument("--name", default="azadrah")
    parser.add_argument("--private", action="store_true", default=True)
    parser.add_argument("--public", dest="private", action="store_false")
    parser.add_argument("--render", action="store_true", help="deploy on Render afterwards")
    parser.add_argument("--region", default="frankfurt")
    args = parser.parse_args()

    if args.provider == "github":
        token = os.getenv("GITHUB_TOKEN", "").strip()
        if not token:
            raise SystemExit("GITHUB_TOKEN is required (classic token with `repo` scope)")
        me = _api("https://api.github.com/user", token, method="GET")
        user = me["login"]
        _api("https://api.github.com/user/repos", token,
             {"name": args.name, "private": args.private, "auto_init": False,
              "description": "آزادراه — فروشگاه اشتراک"}, method="POST")
        repo_url = f"https://github.com/{user}/{args.name}"
        clone_url = f"https://x-access-token:{token}@github.com/{user}/{args.name}.git"
    else:
        token = os.getenv("GITLAB_TOKEN", "").strip()
        if not token:
            raise SystemExit("GITLAB_TOKEN is required (scope: api)")
        project = _api("https://gitlab.com/api/v4/projects", token,
                       {"name": args.name, "visibility": "private"}, gitlab=True)
        repo_url = project["web_url"]
        clone_url = f"https://oauth2:{token}@gitlab.com/{project['path_with_namespace']}.git"

    work = stage()
    git = ["git", "-C", str(work)]
    subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["-c", "user.email=deploy@azadrah", "-c", "user.name=Azadrah",
                          "commit", "-qm", "آزادراه — نسخهٔ عملیاتی"], check=True)
    subprocess.run(git + ["remote", "add", "origin", clone_url], check=True)
    subprocess.run(git + ["push", "-q", "-u", "origin", "main"], check=True)
    print(f"pushed: {repo_url}")
    shutil.rmtree(work, ignore_errors=True)

    if args.render:
        render_key = os.getenv("RENDER_API_KEY", "").strip()
        if not render_key:
            key_file = pathlib.Path.home() / ".render-api-key"
            render_key = key_file.read_text().strip() if key_file.exists() else ""
        if not render_key:
            raise SystemExit("RENDER_API_KEY (or ~/.render-api-key) is required for --render")
        env = {**os.environ, "RENDER_API_KEY": render_key}
        subprocess.run([sys.executable, str(ROOT / "deploy" / "deploy_render.py"),
                        "--repo", repo_url, "--region", args.region], check=True, env=env)
    else:
        print("now run:\n  RENDER_API_KEY=… python deploy/deploy_render.py --repo " + repo_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
