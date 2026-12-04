"""Run a real localhost HTTP smoke test, including server process restart. No model calls."""
import json
import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--github-mock", action="store_true")
    args = parser.parse_args()
    mode = "github" if args.github_mock else "dry_run"
    root = Path(__file__).resolve().parents[1]
    (root / "artifacts").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="smoke-", dir=root / "artifacts") as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        token = secrets.token_urlsafe(32)
        env = dict(os.environ, APP_AUTH_TOKEN=token, OPSPILOT_MODE="deterministic",
                   EXECUTION_MODE=mode, OPSPILOT_DATA_DIR=directory, LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
        if args.github_mock:
            env.update(GITHUB_TOKEN=secrets.token_urlsafe(32), GITHUB_OWNER="northstar-demo", GITHUB_REPO="opspilot-incidents")
        factory = "github_smoke_app:create_app" if args.github_mock else "opspilot.api:create_app"
        command = [sys.executable, "-m", "uvicorn", factory, "--factory",
                   "--host", "127.0.0.1", "--port", str(port), "--workers", "1"]
        if args.github_mock:
            command.extend(["--app-dir", "tests"])
        subprocess.run([sys.executable, "-m", "opspilot.knowledge.cli", "ingest", "--mode", "deterministic"],
                       cwd=root, env=env, stdout=subprocess.DEVNULL, check=True)

        def stop(process):
            # On Windows the venv executable can be a launcher with a Python child.
            # Terminating only the launcher leaves the actual server/DB handles alive.
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            else:
                process.terminate()
            process.wait(timeout=10)
            for _ in range(50):
                with socket.socket() as probe:
                    probe.settimeout(0.2)
                    if probe.connect_ex(("127.0.0.1", port)) != 0:
                        return
                time.sleep(0.1)
            raise RuntimeError("Server port remained open after process-tree termination")

        def start():
            process = subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        raise RuntimeError("Smoke server exited before startup")
                    try:
                        if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1, trust_env=False).status_code == 200:
                            return process
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                raise RuntimeError("Smoke server startup timeout")
            except BaseException:
                stop(process)
                raise

        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                          headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
            process = start()
            try:
                assert client.get("/workflows", headers={"Authorization": "Bearer invalid"}).status_code == 401
                response = client.post("/workflows", json={"title": "Demo API outage",
                    "description": "Synthetic demo API responds with 503 errors.", "service": "demo-api"})
                assert response.status_code == 201, response.status_code
                view = response.json()
                assert view["status"] == "awaiting_approval"
            finally:
                stop(process)
            process = start()
            try:
                workflow_id = view["workflow_id"]
                restored = client.get(f"/workflows/{workflow_id}").json()
                assert restored["status"] == "awaiting_approval"
                decision = {"decision": "approved", "action_hash": restored["pending_action_hash"]}
                result = client.post(f"/workflows/{workflow_id}/decision", json=decision)
                assert result.status_code == 200, result.status_code
                assert result.json()["status"] == "completed"
                assert result.json()["state"]["result"]["mode"] == mode
                assert result.json()["execution"]["status"] == ("succeeded" if args.github_mock else "simulated")
                if args.github_mock:
                    assert len(result.json()["execution_attempts"]) == 1
                    assert result.json()["execution"]["issue_number"] == 42
                assert client.post(f"/workflows/{workflow_id}/decision", json=decision).status_code == 409
            finally:
                stop(process)
            if args.github_mock:
                # Restart again AFTER confirmed mock execution: restore the outcome without another POST.
                process = start()
                try:
                    confirmed = client.get(f"/workflows/{workflow_id}").json()
                    assert confirmed["execution"]["status"] == "succeeded"
                    assert len(confirmed["execution_attempts"]) == 1
                    reconciled = client.post(f"/workflows/{workflow_id}/reconcile").json()
                    assert reconciled["execution"]["issue_number"] == 42
                    assert len(reconciled["execution_attempts"]) == 1
                finally:
                    stop(process)
    print(json.dumps({"smoke": "passed", "agent_mode": "deterministic", "execution_mode": mode, "github_transport": "mock" if args.github_mock else "unused",
                      "process_restart": "passed", "port_closed_before_restart": True,
                      "post_execution_restart": "passed" if args.github_mock else "not_exercised",
                      "repeat_approval": "409", "live_llm_calls": 0, "real_external_writes": 0}))


if __name__ == "__main__":
    main()
