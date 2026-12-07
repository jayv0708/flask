"""Build and deploy to an isolated, single-node Minikube profile (standard library only)."""

import argparse
import json
import re
import secrets
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "sde-assignment"


def run(args, **kwargs):
    return subprocess.run(args, check=True, text=True, cwd=ROOT, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="sde-assignment")
    parser.add_argument("--image", default="flask-mongodb-app:1.0.0")
    parser.add_argument("--skip-start", action="store_true")
    parser.add_argument("--skip-build", action="store_true", help="Use an already pushed image")
    args = parser.parse_args()
    for tool in ("docker", "minikube", "kubectl"):
        if not shutil.which(tool):
            parser.error(f"Install {tool} and add it to PATH first (see README).")
    mk = ["minikube", "--profile", args.profile]
    kube = ["kubectl", "--context", args.profile]
    if not args.skip_start:
        run(mk + ["start", "--driver=docker", "--cpus=4", "--memory=6144", "--nodes=1"])
    run(mk + ["addons", "enable", "metrics-server"])
    # Pull through Docker Desktop, then import into the node. This avoids node-side
    # registry DNS/IPv6 issues and makes the database image available before rollout.
    mongo_yaml = (ROOT / "k8s/03-mongodb.yaml").read_text()
    mongo_image = re.search(r"^\s*image:\s*(\S+)", mongo_yaml, re.MULTILINE).group(1)
    run(["docker", "pull", mongo_image])
    run(mk + ["image", "load", "--daemon", mongo_image])
    if not args.skip_build:
        run(mk + ["image", "build", "-t", args.image, "."])
    run(kube + ["apply", "-f", "k8s/00-namespace.yaml"])
    found = run(
        kube + ["-n", NAMESPACE, "get", "secret", "mongo-credentials", "--ignore-not-found", "-o", "name"],
        capture_output=True,
    ).stdout.strip()
    if not found:
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "metadata": {"name": "mongo-credentials", "namespace": NAMESPACE},
            "stringData": {
                "root-username": "admin",
                "root-password": secrets.token_urlsafe(32),
                "app-username": "flask_app",
                "app-password": secrets.token_urlsafe(32),
            },
        }
        run(kube + ["create", "-f", "-"], input=json.dumps(secret), capture_output=True)
        print("Created random database credentials (not printed or saved to disk).")
    else:
        print("Preserving existing database credentials.")
    manifests = run(kube + ["kustomize", "k8s"], capture_output=True).stdout
    expected = "image: flask-mongodb-app:1.0.0"
    if expected not in manifests:
        raise RuntimeError("Expected image missing from rendered manifests")
    manifests = manifests.replace(expected, "image: " + args.image)
    run(kube + ["apply", "-f", "-"], input=manifests)
    for resource in ("statefulset/mongodb", "deployment/flask"):
        run(kube + ["-n", NAMESPACE, "rollout", "status", resource, "--timeout=300s"])
    run(kube + ["-n", NAMESPACE, "get", "pods,svc,pvc,hpa"])
    print(
        f"\nOpen a second terminal: kubectl --context {args.profile} -n {NAMESPACE} port-forward svc/flask 5000:5000"
    )
    print("Then: python scripts/smoke_test.py")


if __name__ == "__main__":
    main()
