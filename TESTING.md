# Test evidence and reproduction

## Completed live Kubernetes verification

**PASS.** The application was built and deployed on Minikube **v1.39.0**, Kubernetes **v1.37.0**, using Docker Desktop's Linux engine. The final verifier completed at **2026-11-19T21:07:48.604905+05:30**. The deployment is retained in the `sde-assignment` profile and namespace.

| Live check | Result |
| --- | --- |
| Two ready Flask replicas before traffic | Passed |
| Explicit MongoDB PV/PVC bound at 1Gi | Passed |
| In-cluster MongoDB DNS resolves to its ClusterIP | Passed |
| Valid database credentials accepted | Passed |
| Anonymous/wrong-password database access denied | Passed |
| Application account denied administrative access | Passed |
| HTTP welcome, POST and GET round trips | Passed |
| Shared data read through both Flask replicas | Passed |
| MongoDB Pod replaced with a different UID; data retained | Passed |
| CPU-driven scale-up | **2 to 5 replicas** |
| Automatic scale-down after traffic | **5 to 2 replicas** |
| Desired replica bounds during the load test | Stayed within 2–5 |

### Measured cluster traffic

| Measurement | Final run |
| --- | --- |
| Duration / concurrent workers | 180.12 seconds / 64 |
| Successful / failed HTTP requests | 73,193 / 0 |
| Throughput | 406.35 requests/second |
| Mean request latency | 156.83 ms |
| HPA target / peak measured average CPU | 70% / 148% of requested CPU |
| HPA observations saved | 115 |

Traffic ran **inside Kubernetes through the Flask Service**. No manual replica scaling was used. The HPA used actual Metrics Server data and retained its 300-second scale-down stabilization setting. The 70% target is measured against each Flask container's 200m CPU request. These are local functional test measurements, not production capacity estimates.

Evidence: [complete verifier report](test-results/cluster-results.json), [compact summary](test-results/summary.json), [HPA timeline CSV](test-results/hpa-observations.csv), [resource snapshot](test-results/kubernetes-resources.json), and [final status](test-results/cluster-status.txt). The report includes the test document, both MongoDB Pod UIDs, Service DNS address, HPA conditions/metrics, and replica observations.

## Automated application and manifest tests

**29 tests passed, zero skipped, zero failed**, with **98% application statement coverage**, against the authenticated MongoDB instance deployed in Kubernetes. Host-side tests used a temporary loopback-only database port-forward, which was stopped after testing. The deployed Gunicorn/Flask containers were separately exercised through HTTP by the live verifier and load Job.

See [cluster pytest output](test-results/cluster-pytest.txt), [JUnit XML](test-results/cluster-junit.xml), and [coverage](test-results/cluster-coverage.json). The suite covers input validation, MongoDB interactions, authentication/least privilege, and strict Kubernetes schemas and assignment settings. Earlier native Windows MongoDB test results remain in `native-results.json`, `pytest.txt`, `junit.xml`, and `coverage.json`; they are separate from the live cluster evidence.

## Issues encountered and fixes

- The first authoring session could not start Docker Desktop. After Docker became available, the Flask image built successfully and deployed with Gunicorn.
- The node initially failed to pull MongoDB through an unreachable IPv6 registry address. Pulling through Docker Desktop, retrying the stalled layer, and importing the image into Minikube resolved it. The deploy script now preloads the configured MongoDB image through Docker before rollout.
- Two earlier monitoring attempts encountered a kubectl timeout or a long host interruption. Their reports are retained under [attempts](test-results/attempts/). The verifier now checkpoints observations, retries transient reads, bounds API requests, keeps Windows awake during its run, and requires a two-replica baseline before traffic. The final successful run used a three-minute traffic phase and verified both scaling directions.
- CPU fell before replicas scaled down, as expected from the configured 300-second stabilization window. The test waited for HPA to return to two; it did not manually scale the Deployment.

The provided remote CI workflow and registry push instructions have not been executed remotely; no registry account or destination was supplied. All Kubernetes outcomes above were measured locally.

## Reproduce on Minikube

After Docker is healthy:

```text
python scripts/deploy.py
python scripts/verify_cluster.py --autoscaling --load-seconds 180
```

The verifier records real observations in `test-results/cluster-results.json`. It fails if DNS/auth/persistence checks fail, the traffic Job fails, Flask never scales above two replicas, the desired replica count leaves 2–5, or the Deployment does not return to two ready replicas after traffic stops. It intentionally deletes `mongodb-0` for the persistence check. Run in the provided assignment profile.

The test Job sends concurrent requests through the **cluster Service**, rather than a port-forward pinned to one Flask Pod. This allows the traffic to reach the deployment through Kubernetes routing. Inspect actual CPU and HPA data because request rate alone is not an autoscaling metric.

## Manual autoscaling scenario

```text
kubectl --context sde-assignment -n sde-assignment create configmap assignment-load --from-file=scripts/load_test.py
kubectl --context sde-assignment -n sde-assignment apply -f examples/load-test-job.yaml
kubectl --context sde-assignment -n sde-assignment get hpa flask --watch
```

In another terminal:

```text
kubectl --context sde-assignment -n sde-assignment top pods
kubectl --context sde-assignment -n sde-assignment get deployment flask --watch
kubectl --context sde-assignment -n sde-assignment logs -f job/assignment-load
```

Before repeating a completed Job, delete it with `kubectl --context sde-assignment -n sde-assignment delete job assignment-load`. To replace the ConfigMap, use `kubectl create configmap ... --dry-run=client -o yaml` piped to `kubectl apply -f -`, as the verifier does. If using a registry image, update the Job's image too.

Expected behavior, also confirmed in the completed run above: CPU rises past the 70% target, HPA increases Flask replicas without exceeding five, traffic ends after the configured duration, then replicas eventually return to two after the scale-down stabilization period. If no scale-up occurs, check Metrics Server and actual CPU utilization. Increase load concurrency in the Job only if needed, and rerun to gather evidence rather than asserting expected behavior.

## Other useful scenarios

| Scenario | Procedure and pass condition |
| --- | --- |
| Database writes and reads | Run `python scripts/smoke_test.py` through a Flask port-forward; require `201` insertion and retrieval of the unique document without `_id`. |
| Persistence | Run the cluster verifier; require a replacement MongoDB Pod with a different UID and successful retrieval of the same document. |
| Authentication | The verifier executes real PyMongo operations inside a Flask Pod; require valid app access, denial of anonymous and wrong-password requests, and denial of admin access. |
| DNS | Resolve the configured MongoDB FQDN from a Flask Pod; require a valid ClusterIP address. |
| Database outage | During a controlled MongoDB restart, readiness can return `503` while liveness remains `200`; the app should recover when the database becomes available. |
| Scale-down | Stop the traffic Job, retain CPU observations, and wait for two ready Flask replicas after stabilization. |

The CI workflow is provided for future execution; no remote CI run or registry publication is claimed in this submission.
