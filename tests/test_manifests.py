from pathlib import Path

import yaml
from kubernetes_validate import validate

ROOT = Path(__file__).resolve().parents[1]


def resources():
    return [
        doc
        for path in sorted((ROOT / "k8s").glob("[0-9]*.yaml"))
        for doc in yaml.safe_load_all(path.read_text())
        if doc
    ]


def test_kubernetes_schemas():
    for resource in resources():
        validate(resource, desired_version="1.34.0", strict=True)
    job = yaml.safe_load((ROOT / "examples/load-test-job.yaml").read_text())
    validate(job, desired_version="1.34.0", strict=True)
    secret = yaml.safe_load((ROOT / "examples/secret.example.yaml").read_text())
    validate(secret, desired_version="1.34.0", strict=True)


def test_assignment_contract():
    docs = resources()
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    statefulset = next(d for d in docs if d["kind"] == "StatefulSet")
    assert deployment["spec"]["replicas"] >= 2
    for workload in (deployment, statefulset):
        for container in workload["spec"]["template"]["spec"]["containers"]:
            assert container["resources"] == {
                "requests": {"cpu": "200m", "memory": "250M"},
                "limits": {"cpu": "500m", "memory": "500M"},
            }
    hpa = next(d for d in docs if d["kind"] == "HorizontalPodAutoscaler")["spec"]
    assert (hpa["minReplicas"], hpa["maxReplicas"]) == (2, 5)
    assert hpa["metrics"][0]["resource"]["target"]["averageUtilization"] == 70
    assert "--auth" in statefulset["spec"]["template"]["spec"]["containers"][0]["args"]
    services = [d for d in docs if d["kind"] == "Service" and "mongo" in d["metadata"]["name"]]
    assert all(d["spec"].get("type", "ClusterIP") == "ClusterIP" for d in services)
    claim = next(d for d in docs if d["kind"] == "PersistentVolumeClaim")
    volume = next(d for d in docs if d["kind"] == "PersistentVolume")
    assert claim["spec"]["volumeName"] == volume["metadata"]["name"]


def test_mongodb_bootstrap_is_identical_for_compose_and_kubernetes():
    config = next(
        d for d in resources() if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "mongo-init"
    )
    assert (
        config["data"]["01-create-user.js"].strip() == (ROOT / "examples/mongo-init.js").read_text().strip()
    )
