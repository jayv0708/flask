"""Record live DNS, auth, persistence and optional autoscaling checks. Requires a deployed cluster."""

import argparse
import ctypes
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError

from smoke_test import fetch, smoke

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", default="sde-assignment")
    parser.add_argument(
        "--autoscaling", action="store_true", help="Also run 8 minutes of traffic, then verify scale-down"
    )
    parser.add_argument("--image", default="flask-mongodb-app:1.0.0")
    parser.add_argument("--load-seconds", type=int, default=480)
    parser.add_argument("--concurrency", type=int, default=64)
    parser.add_argument("--output", default="test-results/cluster-results.json")
    args = parser.parse_args()
    if args.load_seconds < 120 or args.concurrency < 1:
        parser.error("Use at least 120 load seconds and positive concurrency")
    base = ["kubectl", "--context", args.context, "-n", "sde-assignment"]
    report = {
        "context": args.context,
        "started_at_unix": time.time(),
        "checks": {},
        "hpa_samples": [],
        "result": "RUNNING",
    }
    target = ROOT / args.output
    target.parent.mkdir(parents=True, exist_ok=True)
    forward = None
    load_created = False
    phase = "baseline"

    def checkpoint():
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        temporary.replace(target)

    def kube(*command, input_text=None, timeout=60):
        options = [] if command[0] in ("rollout", "wait") else ["--request-timeout=20s"]
        attempts = 3 if command[0] in ("get", "version") else 1
        for attempt in range(attempts):
            try:
                return subprocess.run(
                    base + options + list(command),
                    input=input_text,
                    check=True,
                    text=True,
                    capture_output=True,
                    timeout=timeout,
                    cwd=ROOT,
                ).stdout
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
                if attempt + 1 == attempts:
                    raise
                report.setdefault("transient_read_errors", []).append(
                    {"command": command[0], "error_type": type(error).__name__, "time_unix": time.time()}
                )
                checkpoint()
                time.sleep(3)

    def wait_until(callback, timeout, description):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if callback():
                    return
            except (URLError, OSError, subprocess.SubprocessError, KeyError):
                pass
            time.sleep(5)
        raise TimeoutError(description)

    def ready(url):
        return fetch(url, "/health/ready")[0] == 200

    def snapshot():
        hpa = json.loads(kube("get", "hpa", "flask", "-o", "json"))
        deploy = json.loads(kube("get", "deployment", "flask", "-o", "json"))
        sample = {
            "time_unix": time.time(),
            "phase": phase,
            "hpa": hpa.get("status", {}),
            "deployment": deploy.get("status", {}),
        }
        report["hpa_samples"].append(sample)
        checkpoint()
        print(
            "HPA replicas:",
            sample["hpa"].get("currentReplicas"),
            "desired:",
            sample["hpa"].get("desiredReplicas"),
            flush=True,
        )
        return sample

    try:
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        checkpoint()
        report["kubernetes_version"] = json.loads(kube("version", "-o", "json"))["serverVersion"]
        kube("rollout", "status", "deployment/flask", "--timeout=300s", timeout=310)
        kube("rollout", "status", "statefulset/mongodb", "--timeout=300s", timeout=310)
        deployment = json.loads(kube("get", "deployment", "flask", "-o", "json"))
        assert deployment["status"]["readyReplicas"] >= 2
        report["checks"]["two_ready_flask_replicas"] = "PASS"
        claim = json.loads(kube("get", "pvc", "mongo-data", "-o", "json"))
        volume = json.loads(kube("get", "pv", "flask-mongo-pv", "-o", "json"))
        assert claim["status"]["phase"] == volume["status"]["phase"] == "Bound"
        assert claim["spec"]["volumeName"] == volume["metadata"]["name"]
        report["checks"]["persistent_storage_bound"] = "PASS"
        report["storage"] = {
            "pvc": claim["metadata"]["name"],
            "pv": volume["metadata"]["name"],
            "capacity": volume["spec"]["capacity"],
            "path": volume["spec"]["hostPath"]["path"],
        }
        dns = kube(
            "exec",
            "deployment/flask",
            "--",
            "python",
            "-c",
            "import socket; print(socket.gethostbyname('mongodb.sde-assignment.svc.cluster.local'))",
        )
        service = json.loads(kube("get", "service", "mongodb", "-o", "json"))
        assert dns.strip() == service["spec"]["clusterIP"]
        assert service["spec"]["type"] == "ClusterIP"
        report["checks"]["dns"] = {"result": "PASS", "address": dns.strip()}
        auth_code = """
import os
from pymongo import MongoClient
from pymongo.errors import OperationFailure
host = os.environ['MONGODB_HOST']
for options in ({}, {'username': os.environ['MONGODB_USERNAME'], 'password': 'intentionally-wrong', 'authSource': 'flask_db'}):
    try:
        with MongoClient(host, serverSelectionTimeoutMS=3000, **options) as c:
            c.flask_db.data.find_one()
    except OperationFailure:
        continue
    raise SystemExit('Unauthenticated or invalid credentials unexpectedly succeeded')
from app import create_app
c = create_app().extensions['mongo_client']
assert c.flask_db.command('connectionStatus')['authInfo']['authenticatedUsers']
try:
    c.admin.command('usersInfo')
except OperationFailure:
    print('PASS: valid app auth; anonymous, wrong password and admin access denied')
else:
    raise SystemExit('App account unexpectedly has admin privileges')
"""
        report["checks"]["authentication"] = kube(
            "exec", "deployment/flask", "--", "python", "-c", auth_code
        ).strip()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        forward = subprocess.Popen(
            base + ["port-forward", "svc/flask", f"{port}:5000", "--address=127.0.0.1"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        url = f"http://127.0.0.1:{port}"
        wait_until(lambda: ready(url), 60, "Port-forward did not become ready")
        document = smoke(url)
        report["checks"]["http_round_trip"] = "PASS"
        report["persistence_document"] = document
        flask_pods = json.loads(kube("get", "pods", "-l", "app=flask", "-o", "json"))["items"]
        tested_pods = []
        for pod in flask_pods:
            if pod["metadata"].get("deletionTimestamp"):
                continue
            code = (
                "import json, urllib.request; "
                "rows=json.load(urllib.request.urlopen('http://127.0.0.1:5000/data',timeout=10)); "
                f"assert {document!r} in rows; print('PASS')"
            )
            assert kube("exec", pod["metadata"]["name"], "--", "python", "-c", code).strip() == "PASS"
            tested_pods.append(pod["metadata"]["name"])
        assert len(tested_pods) >= 2
        report["checks"]["shared_data_across_replicas"] = {"result": "PASS", "pods": tested_pods}
        print("PASS: DNS, storage, authentication, HTTP and shared data across replicas", flush=True)
        checkpoint()
        old_uid = json.loads(kube("get", "pod", "mongodb-0", "-o", "json"))["metadata"]["uid"]
        kube("delete", "pod", "mongodb-0", "--wait=true", timeout=120)

        def replacement_ready():
            pod = json.loads(kube("get", "pod", "mongodb-0", "-o", "json"))
            return pod["metadata"]["uid"] != old_uid and any(
                c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", [])
            )

        wait_until(replacement_ready, 300, "Replacement MongoDB pod did not become ready")
        wait_until(lambda: ready(url), 90, "API did not recover after MongoDB restart")
        assert document in json.loads(fetch(url, "/data")[1])
        report["checks"]["pod_restart_persistence"] = "PASS"
        report["mongodb_pod_uids"] = {
            "before": old_uid,
            "after": json.loads(kube("get", "pod", "mongodb-0", "-o", "json"))["metadata"]["uid"],
        }
        print("PASS: MongoDB Pod replacement preserved data", flush=True)
        checkpoint()
        if args.autoscaling:
            report["hpa_spec"] = json.loads(kube("get", "hpa", "flask", "-o", "json"))["spec"]
            kube(
                "wait",
                "--for=condition=Available",
                "apiservice/v1beta1.metrics.k8s.io",
                "--timeout=180s",
                timeout=190,
            )

            def metrics_ready():
                sample = snapshot()
                return any(
                    c.get("type") == "ScalingActive" and c.get("status") == "True"
                    for c in sample["hpa"].get("conditions", [])
                )

            wait_until(metrics_ready, 180, "HPA has no usable CPU metrics")
            kube("delete", "job", "assignment-load", "--ignore-not-found=true", "--wait=false")

            def baseline_two():
                sample = snapshot()
                return (
                    sample["hpa"].get("currentReplicas") == 2
                    and sample["deployment"].get("readyReplicas") == 2
                )

            wait_until(baseline_two, 660, "Flask did not return to 2 baseline replicas before traffic")
            cm = kube(
                "create",
                "configmap",
                "assignment-load",
                "--from-file=scripts/load_test.py",
                "--dry-run=client",
                "-o",
                "yaml",
            )
            kube("apply", "-f", "-", input_text=cm)
            job = (
                (ROOT / "examples/load-test-job.yaml")
                .read_text()
                .replace("flask-mongodb-app:1.0.0", args.image)
                .replace('"480"', f'"{args.load_seconds}"')
                .replace('"64"', f'"{args.concurrency}"')
                .replace("activeDeadlineSeconds: 540", f"activeDeadlineSeconds: {args.load_seconds + 60}")
            )
            kube("apply", "-f", "-", input_text=job)
            load_created = True
            phase = "load"
            report["traffic_started_at_unix"] = time.time()
            deadline = time.monotonic() + args.load_seconds + 90
            scaled = False
            while time.monotonic() < deadline:
                sample = snapshot()
                replicas = sample["hpa"].get("currentReplicas", 0)
                desired = sample["hpa"].get("desiredReplicas", 0)
                assert 2 <= desired <= 5, f"Desired replica count outside bounds: {desired}"
                scaled = scaled or replicas > 2
                state = json.loads(kube("get", "job", "assignment-load", "-o", "json")).get("status", {})
                report["load_job_status"] = state
                checkpoint()
                if state.get("succeeded") or state.get("failed"):
                    break
                time.sleep(10)
            report["load_test_output"] = kube("logs", "job/assignment-load")
            report["load_test"] = json.loads(report["load_test_output"])
            assert state.get("succeeded"), "Traffic job failed or timed out; inspect load_test_output"
            assert scaled, "No HPA scale-up observed; increase concurrency after checking CPU metrics"
            report["checks"]["autoscaling_up"] = "PASS"
            kube("delete", "job", "assignment-load", "--wait=true")
            load_created = False
            phase = "cooldown"
            report["traffic_stopped_at_unix"] = time.time()

            def scaled_down():
                sample = snapshot()
                return (
                    sample["hpa"].get("currentReplicas") == 2
                    and sample["deployment"].get("readyReplicas") == 2
                )

            wait_until(scaled_down, 660, "HPA did not return to 2 replicas after traffic stopped")
            report["checks"]["autoscaling_down"] = "PASS"
        else:
            report["checks"]["autoscaling"] = "NOT RUN (pass --autoscaling)"
        report["result"] = "PASS"
    except Exception as error:
        report["result"] = "FAIL"
        report["error"] = f"{type(error).__name__}: {error}"
        print(report["error"], file=sys.stderr)
    finally:
        if load_created:
            try:
                kube("delete", "job", "assignment-load", "--ignore-not-found=true")
            except subprocess.SubprocessError:
                pass
        if forward:
            forward.terminate()
            forward.wait(timeout=10)
        report["finished_at_unix"] = time.time()
        if report["result"] == "RUNNING":
            report["result"] = "INTERRUPTED"
        checkpoint()
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        print("Results:", target)
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
