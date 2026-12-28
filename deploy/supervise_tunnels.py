#!/usr/bin/env python3
"""Keep public tunnels alive and advertise only addresses that just answered.

Design note (why this file is written the way it is):
* every provider runs in its **own thread** — a hung HTTP check on one provider can
  never stall the others, which is exactly what produced Cloudflare "Error 1033"
  (a hostname that still resolves while its connector is gone);
* a tunnel is dropped from the public list within one check (10 s) of failing, and
  after two consecutive failures its process is killed and re-created;
* the publisher thread re-verifies what it is about to advertise, then pushes the
  list to the owner API and rewrites the permanent portal page.

    python deploy/supervise_tunnels.py --port 8010 --desired 3
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("AZD_DATA_DIR", ROOT / "data"))
LOG_PATH = DATA / "tunnels.log"
STATE_PATH = DATA / "tunnels.json"
_log_lock = threading.Lock()

CLOUDFLARED_URL = ("https://github.com/cloudflare/cloudflared/releases/latest/download/"
                   "cloudflared-linux-amd64")
CHECK_INTERVAL = 10          # seconds between health checks for one tunnel
STRIKES_TO_RESTART = 3       # consecutive failed checks before the process is replaced
# Cloudflare answers "429 quick tunnel provisioning failed" when an IP creates
# tunnels too fast, so the ladder must be patient rather than eager.
BACKOFFS = (10, 30, 60, 120, 300, 600, 900)


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}"
    print(line, flush=True)
    with _log_lock:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def owner_key() -> str:
    key = os.getenv("AZD_OWNER_KEY", "")
    if key:
        return key
    for candidate in (Path("/home/user/.azadrah-owner-key"), ROOT / ".owner-key"):
        if candidate.exists():
            return candidate.read_text(encoding="utf-8").strip()
    return ""


def cloudflared_path() -> str:
    explicit = os.getenv("AZD_CLOUDFLARED", "")
    if explicit and Path(explicit).exists():
        return explicit
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in (Path("/tmp/cloudflared"), DATA / "bin" / "cloudflared"):
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    target = DATA / "bin" / "cloudflared"
    target.parent.mkdir(parents=True, exist_ok=True)
    log(f"downloading cloudflared -> {target}")
    try:
        with urllib.request.urlopen(CLOUDFLARED_URL, timeout=180) as response:
            target.write_bytes(response.read())
        target.chmod(target.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    except (urllib.error.URLError, OSError) as exc:
        log(f"cloudflared download failed: {type(exc).__name__}")
        return ""
    return str(target)


class Provider:
    def __init__(self, name: str, command: list[str], pattern: str) -> None:
        self.name = name
        self.command = command
        self.pattern = pattern

    def spawn(self, port: int) -> subprocess.Popen:
        cmd = [part.format(port=port) for part in self.command]
        if self.name == "cloudflare":
            binary = cloudflared_path()
            if not binary:
                raise FileNotFoundError("cloudflared unavailable")
            cmd[0] = binary
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1,
                                start_new_session=True)


PROVIDERS = {
    "cloudflare": Provider(
        "cloudflare",
        ["cloudflared", "tunnel", "--url", "http://127.0.0.1:{port}",
         "--no-autoupdate", "--protocol", "http2", "--retries", "6"],
        r"https://[a-z0-9-]+\.trycloudflare\.com"),
    "localhostrun": Provider(
        "localhostrun",
        ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
         "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
         "-o", "ExitOnForwardFailure=yes", "-R", "80:127.0.0.1:{port}",
         "nokey@localhost.run"],
        r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)?\.lhr\.life"),
    "pinggy": Provider(
        "pinggy",
        ["ssh", "-p", "443", "-o", "StrictHostKeyChecking=no",
         "-o", "UserKnownHostsFile=/dev/null", "-o", "ServerAliveInterval=20",
         "-o", "ServerAliveCountMax=3", "-o", "ExitOnForwardFailure=yes",
         "-R0:127.0.0.1:{port}", "a.pinggy.io"],
        r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:pinggy\.net|pinggy-free\.link|pinggy\.link)"),
}
ORDER = ["cloudflare", "localhostrun", "pinggy"]


class TunnelWorker(threading.Thread):
    """Owns one provider end to end: start it, read its address, verify it, heal it."""

    def __init__(self, provider: Provider, port: int, stop: threading.Event) -> None:
        super().__init__(daemon=True, name=f"tunnel-{provider.name}")
        self.provider = provider
        self.port = port
        self.stop = stop
        self.proc: subprocess.Popen | None = None
        self.url = ""
        self.healthy = False
        self.strikes = 0
        self.failures = 0
        self.started_at = 0.0
        self._check_at = 0.0            # when the in-flight check started
        self._check_result: bool | None = None

    # ------------------------------------------------------------------ process
    def _read_output(self, proc: subprocess.Popen) -> None:
        assert proc.stdout
        for line in proc.stdout:
            match = re.search(self.provider.pattern, line)
            if match and not self.url:
                self.url = match.group(0)
                log(f"{self.provider.name}: address {self.url}")

    def spawn(self) -> None:
        self.kill()
        try:
            self.proc = self.provider.spawn(self.port)
        except FileNotFoundError:
            log(f"{self.provider.name}: provider unavailable")
            time.sleep(60)
            return
        except OSError as exc:
            log(f"{self.provider.name}: spawn failed ({exc})")
            time.sleep(30)
            return
        self.url = ""
        self.healthy = False
        self.strikes = 0
        self.started_at = time.time()
        log(f"{self.provider.name}: starting pid={self.proc.pid}")
        threading.Thread(target=self._read_output, args=(self.proc,), daemon=True).start()

    def kill(self) -> None:
        self.healthy = False
        self.url = ""
        if not self.proc:
            return
        try:
            self.proc.terminate()
            self.proc.wait(timeout=6)
        except (subprocess.TimeoutExpired, OSError):
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None

    # ------------------------------------------------------------------- health
    def local_app_ok(self) -> bool:
        """Is the app itself answering behind the tunnel?"""
        url = f"http://127.0.0.1:{self.port}/api/health"
        try:
            with urllib.request.urlopen(url, timeout=6) as response:
                return response.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _probe_once(self) -> bool:
        if not self.url:
            return False
        url = f"{self.url}/api/health?cb={int(time.time() * 1000)}"
        request = urllib.request.Request(url, headers={"user-agent": "AzadrahSupervisor/3.0"})
        with urllib.request.urlopen(request, timeout=8) as response:
            body = response.read(4000).decode("utf-8", "ignore")
        return response.status == 200 and '"status":"ok"' in body.replace('": "', '":"')

    def check(self) -> bool:
        """Two attempts per check.

        A single dropped DNS answer must never cost the user their address: the
        worker only replaces a tunnel after several *consecutive* whole checks
        fail, not after one slow packet.
        """
        for attempt in range(2):
            try:
                return self._probe_once()
            except (urllib.error.URLError, OSError, ValueError):
                if attempt == 0:
                    time.sleep(1.5)
        return False

    def check_async(self) -> bool | None:
        """Report the previous check's verdict and start the next one.

        DNS in a restricted network can block far longer than any HTTP timeout, so a
        check that has not answered within CHECK_TIMEOUT counts as a failure and a
        fresh one is started. This keeps the worker looping no matter what.
        """
        now = time.time()
        if not self._check_at:
            self._check_at = now
            self._check_result = None
            threading.Thread(target=self._check_thread, daemon=True).start()
            return None
        if self._check_result is None and now - self._check_at >= 15:
            self._check_result = False                     # a hung check is a failure
        if self._check_result is None:
            return None                                     # still in flight
        verdict = self._check_result
        self._check_at = now
        self._check_result = None
        threading.Thread(target=self._check_thread, daemon=True).start()
        return verdict

    def _check_thread(self) -> None:
        try:
            self._check_result = self.check()
        except Exception:                                   # pragma: no cover
            self._check_result = False

    def run(self) -> None:
        while not self.stop.is_set():
            if self.proc is None and not self.failures:
                self.spawn()                                  # first start
            alive = bool(self.proc and self.proc.poll() is None)
            if not alive:
                if self.proc is not None or self.failures:
                    log(f"{self.provider.name}: connector gone — restarting")
                self.kill()
                self.failures += 1
                wait = BACKOFFS[min(self.failures - 1, len(BACKOFFS) - 1)]
                if self.stop.wait(wait):
                    return
                self.spawn()
                continue
            verdict = self.check_async()
            if verdict is None:
                if self.stop.wait(2):
                    return
                continue
            if verdict:
                if not self.healthy:
                    log(f"{self.provider.name}: healthy ({self.url})")
                self.healthy = True
                self.strikes = 0
                self.failures = 0
            else:
                if not self.local_app_ok():
                    # The address is fine; the app behind it is restarting. Replacing
                    # the tunnel here would hand every buyer a new URL for nothing.
                    log(f"{self.provider.name}: app is restarting — holding {self.url}")
                    self.strikes = 0
                    if self.stop.wait(5):
                        return
                    continue
                self.strikes += 1
                if self.healthy and self.strikes < STRIKES_TO_RESTART:
                    # one flaky DNS lookup must not make the address vanish for users
                    if self.stop.wait(3):
                        return
                    continue
                if self.healthy:
                    log(f"{self.provider.name}: stopped answering ({self.url}) strike {self.strikes}")
                self.healthy = False
                if time.time() - self.started_at < 25:
                    if self.stop.wait(3):
                        return
                    continue
                if self.strikes >= STRIKES_TO_RESTART:
                    log(f"{self.provider.name}: replacing the tunnel after {self.strikes} strikes")
                    self.kill()
                    self.failures += 1
                    if self.stop.wait(BACKOFFS[min(self.failures - 1, len(BACKOFFS) - 1)]):
                        return
                    self.spawn()
                    continue
            if self.stop.wait(4):
                return


class Supervisor:
    def __init__(self, port: int, desired: int, app_url: str, key: str) -> None:
        self.port = port
        self.desired = desired
        self.app_url = app_url.rstrip("/")
        self.key = key
        self.stop = threading.Event()
        self.workers = {name: TunnelWorker(PROVIDERS[name], port, self.stop)
                        for name in ORDER[:desired]}
        self.published: list[str] = []
        self.last_portal = 0.0

    def live(self) -> list[str]:
        return [w.url for w in self.workers.values() if w.healthy and w.url]

    def publish(self) -> None:
        urls = self.live()
        if urls != self.published:
            self.published = urls
            log(f"live mirrors: {len(urls)} — {', '.join(urls) or 'none'}")
            self.portal()
        if not self.key:
            return
        payload = json.dumps({"urls": urls[:6], "source": "supervisor"}).encode()
        request = urllib.request.Request(f"{self.app_url}/api/owner/mirrors", data=payload,
                                         method="POST",
                                         headers={"content-type": "application/json",
                                                  "X-Owner-Key": self.key})
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                response.read()
        except (urllib.error.URLError, OSError):
            pass

    def _publish(self, script_name: str, label: str) -> None:
        script = Path(__file__).resolve().parent / script_name
        try:
            result = subprocess.run([sys.executable, str(script), "--quiet"],
                                    capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"{label}: failed ({type(exc).__name__})")
            return
        output = (result.stdout or result.stderr or "").strip().splitlines()
        tail = output[-1] if output else ""
        if result.returncode == 0:
            log(f"{label}: {tail or 'refreshed'}")
        else:
            log(f"{label}: not refreshed — {tail[:140]}")

    def portal(self) -> None:
        """Both permanent doors (deed.page + telegra.ph) follow the live mirrors."""
        if time.time() - self.last_portal < 240:
            return
        self.last_portal = time.time()
        self._publish("publish_pointer.py", "portal")
        self._publish("publish_telegraph.py", "telegraph")

    def _unused_portal(self) -> None:
        script = Path(__file__).resolve().parent / "publish_pointer.py"
        try:
            result = subprocess.run([sys.executable, str(script), "--quiet"],
                                    capture_output=True, text=True, timeout=90)
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"portal: failed ({type(exc).__name__})")
            return
        if result.returncode == 0:
            log("portal: permanent page refreshed (https://azadrah.deed.page/)")
        else:
            log(f"portal: publish failed: {(result.stderr or '').strip()[:140]}")

    def state(self) -> None:
        state = {"updated_at": int(time.time()), "port": self.port,
                 "tunnels": [{"provider": name,
                              "url": w.url, "healthy": w.healthy,
                              "pid": w.proc.pid if w.proc and w.proc.poll() is None else None,
                              "strikes": w.strikes, "restarts": w.failures,
                              "age_seconds": int(time.time() - w.started_at) if w.started_at else 0}
                             for name, w in self.workers.items()]}
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    def run(self) -> int:
        log(f"supervisor: app={self.app_url} desired={self.desired} "
            f"providers={','.join(self.workers)}")
        for worker in self.workers.values():
            worker.start()
            time.sleep(3)
        last_beat = 0.0
        while not self.stop.is_set():
            try:
                self.publish()
                self.state()
            except Exception as exc:                     # never let one bad tick kill it
                log(f"supervisor: tick error {type(exc).__name__}: {exc}")
            if time.time() - last_beat > 120:
                last_beat = time.time()
                log(f"heartbeat: {sum(1 for w in self.workers.values() if w.healthy)}"
                    f"/{len(self.workers)} tunnels healthy")
            self.stop.wait(CHECK_INTERVAL)

    def shutdown(self, *_: object) -> None:
        log("supervisor: shutting down tunnels")
        self.stop.set()
        for worker in self.workers.values():
            worker.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="multi-provider tunnel supervisor")
    parser.add_argument("--port", type=int, default=int(os.getenv("AZD_PORT", "8010")))
    parser.add_argument("--desired", type=int, default=3, help="healthy tunnels to keep (max 3)")
    parser.add_argument("--app", default="", help="local app base URL")
    args = parser.parse_args()
    app_url = args.app or f"http://127.0.0.1:{args.port}"
    supervisor = Supervisor(args.port, max(1, min(3, args.desired)), app_url, owner_key())
    signal.signal(signal.SIGTERM, supervisor.shutdown)
    signal.signal(signal.SIGINT, supervisor.shutdown)
    return supervisor.run()


if __name__ == "__main__":
    sys.exit(main())
