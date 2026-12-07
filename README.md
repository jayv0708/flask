# Flask + MongoDB on Kubernetes

A complete source submission for the SDE intern assignment: Flask API, authenticated MongoDB StatefulSet, persistent storage, internal Services, and CPU autoscaling from 2 to 5 Flask replicas.

**Verification status: PASS.** Built and deployed on Minikube/Kubernetes v1.37.0. Live DNS, authentication, shared data, persistent storage, MongoDB Pod replacement, and autoscaling **2 → 5 → 2** passed. All **29 automated tests passed** against the Kubernetes database. The final traffic run completed **73,193 requests with 0 failures**. See [TESTING.md](TESTING.md) and the recorded [test results](test-results/).

## Architecture

```mermaid
flowchart LR
    Host[Local machine] -->|kubectl port-forward :5000| API[Flask ClusterIP Service]
    API --> Flask[Flask Deployment: 2–5 Pods]
    HPA[HPA: target 70% CPU] --> Flask
    Metrics[Metrics Server] --> HPA
    Flask -->|authenticated PyMongo connection| MongoSvc[MongoDB ClusterIP Service :27017]
    MongoSvc --> Mongo[MongoDB StatefulSet: 1 Pod]
    Headless[Headless Service: stable Pod DNS] --- Mongo
    Mongo --> PVC[PVC: mongo-data, 1Gi]
    PVC --> PV[Retained PV: node /data/sde-assignment/mongodb]
```

The Flask Deployment uses Gunicorn, readiness/liveness/startup probes, a non-root user, and a read-only container filesystem with a writable `/tmp`. MongoDB creates a separate `readWrite` user restricted to `flask_db`. Flask never receives the administrator credentials.

## Requirements and files

| Requirement | Implementation |
| --- | --- |
| Welcome page and GET/POST `/data` | [app.py](app.py) |
| Flask image | [Dockerfile](Dockerfile), pinned [requirements.txt](requirements.txt) |
| Namespace and connection settings | [k8s/00-namespace.yaml](k8s/00-namespace.yaml), [k8s/01-config.yaml](k8s/01-config.yaml) |
| PV + PVC, persistent `/data/db` | [k8s/02-storage.yaml](k8s/02-storage.yaml) |
| Authenticated MongoDB StatefulSet and internal Services | [k8s/03-mongodb.yaml](k8s/03-mongodb.yaml) |
| Two Flask replicas and local access through a Service | [k8s/04-flask.yaml](k8s/04-flask.yaml) |
| HPA: 70% CPU, minimum 2, maximum 5 | [k8s/05-hpa.yaml](k8s/05-hpa.yaml) |
| Secrets | Generated in memory by [scripts/deploy.py](scripts/deploy.py); manual [Secret example](examples/secret.example.yaml) |
| Automated cluster verification | [scripts/verify_cluster.py](scripts/verify_cluster.py) |
| Load generation and measured results | [scripts/load_test.py](scripts/load_test.py), [TESTING.md](TESTING.md) |

## 1. Prerequisites

Install Python **3.13**, [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) (Linux containers; WSL 2 on Windows), [kubectl](https://kubernetes.io/docs/tasks/tools/), and [Minikube](https://minikube.sigs.k8s.io/docs/start/). Docker must finish starting successfully. Allow at least 4 CPUs and 6 GiB of memory for this single-node cluster, plus free disk space for images and data. If Docker Desktop cannot start, fix that prerequisite before running Minikube.

Verify these commands in PowerShell, Bash, or a similar terminal:

```text
python --version
docker version
kubectl version --client
minikube version
```

`docker version` must show a **Server** section. The deployment scripts use only Python's standard library; installing the API dependencies is unnecessary for cluster deployment. Run commands below from this project's root directory. The isolated profile/context is `sde-assignment`.

## 2. Deploy everything

```text
python scripts/deploy.py
```

This starts a single-node Minikube profile with the Docker driver, enables Metrics Server, pulls MongoDB through Docker Desktop and preloads it into the node, builds the Flask image directly into Minikube, creates the namespace and random database passwords, applies all resources, and waits for MongoDB and Flask to become ready. Existing Secrets are preserved on rerun because existing MongoDB data retains its initialized users. Use a kubectl version matching the Kubernetes version selected by Minikube.

For an existing compatible Minikube profile:

```text
python scripts/deploy.py --skip-start
```

Inspect the deployment:

```text
kubectl --context sde-assignment -n sde-assignment get pods,svc,pvc,hpa
kubectl --context sde-assignment get pv flask-mongo-pv
kubectl --context sde-assignment -n sde-assignment top pods
```

The PVC should be `Bound`, MongoDB should have one ready Pod, and Flask should initially have two ready Pods. HPA CPU values may take a few minutes to become available.

### Manual equivalent

```text
minikube --profile sde-assignment start --driver=docker --cpus=4 --memory=6144 --nodes=1
minikube --profile sde-assignment addons enable metrics-server
docker pull mongo:8.0.17
minikube --profile sde-assignment image load --daemon mongo:8.0.17
minikube --profile sde-assignment image build -t flask-mongodb-app:1.0.0 .
kubectl --context sde-assignment apply -f k8s/00-namespace.yaml
```

Copy `examples/secret.example.yaml` to a private location, replace both password placeholders with different strong passwords, and apply that copy:

```text
kubectl --context sde-assignment apply -f PATH_TO_YOUR_PRIVATE_SECRET_FILE
kubectl --context sde-assignment apply -k k8s
kubectl --context sde-assignment -n sde-assignment rollout status statefulset/mongodb --timeout=300s
kubectl --context sde-assignment -n sde-assignment rollout status deployment/flask --timeout=300s
```

The checked-in example is intentionally excluded from Kustomize. Applying manifests alone does not generate a Secret; use the deploy script or the manual step above. Keep the namespace name unchanged unless you also update DNS settings, namespaced resources, the PV's `claimRef`, and scripts.

## 3. Access and exercise the API

The prepared local workspace is currently served at [http://127.0.0.1:5000](http://127.0.0.1:5000), with two Flask Pods and one MongoDB Pod running in the `sde-assignment` profile. Its access details are recorded in [app-access.json](test-results/app-access.json). The verified Minikube and kubectl executables for this workspace are under `../../work/tools`; add that directory to the current shell's PATH when using them. Install the prerequisites normally when moving this project to another machine.

Keep this running in a separate terminal:

```text
kubectl --context sde-assignment -n sde-assignment port-forward svc/flask 5000:5000
```

Open [http://localhost:5000](http://localhost:5000), or run:

```text
python scripts/smoke_test.py
```

PowerShell examples:

```powershell
Invoke-RestMethod http://localhost:5000/
Invoke-RestMethod -Method Post -Uri http://localhost:5000/data -ContentType 'application/json' -Body '{"sampleKey":"sampleValue"}'
Invoke-RestMethod http://localhost:5000/data | ConvertTo-Json -Depth 10
```

Bash examples:

```bash
curl http://localhost:5000/
curl -X POST http://localhost:5000/data -H 'Content-Type: application/json' -d '{"sampleKey":"sampleValue"}'
curl http://localhost:5000/data
```

| Endpoint | Response |
| --- | --- |
| `GET /` | `200`, welcome message and current UTC date/time |
| `POST /data` | `201`, `{"status":"Data inserted"}` |
| `GET /data` | `200`, array of documents without MongoDB `_id` fields |
| `GET /health/live` | `200`, process is responsive; independent of MongoDB |
| `GET /health/ready` | `200` when the database connection works; otherwise `503` |

POST requires a JSON object, rejects client-supplied `_id`, and limits request bodies to 1 MiB. Invalid JSON/invalid documents return `400`, a wrong content type returns `415`, and an oversized body returns `413`. Database outages return a generic `503` without exposing connection details. GET intentionally returns the full collection to match the assignment; use bounded pagination before serving large datasets.

## 4. Build and push to a registry

The default local workflow needs no registry account. To submit a pushed image, replace `YOUR_DOCKERHUB_USER` with your actual account and create the repository on Docker Hub:

```text
docker login
docker build -t YOUR_DOCKERHUB_USER/flask-mongodb-app:1.0.0 .
docker push YOUR_DOCKERHUB_USER/flask-mongodb-app:1.0.0
python scripts/deploy.py --image YOUR_DOCKERHUB_USER/flask-mongodb-app:1.0.0 --skip-build
```

The last command deploys that image reference. If your cluster already exists, also pass `--skip-start`. Update the image in `k8s/04-flask.yaml` if applying YAML manually, and pass the same `--image` to the cluster verifier. For a private registry, create an appropriate registry Secret and add `imagePullSecrets` to the Flask Pod and load-test Job. Use a unique tag or digest for future releases to avoid cached-image ambiguity with `IfNotPresent`.

## 5. Run live Kubernetes tests

```text
python scripts/verify_cluster.py
python scripts/verify_cluster.py --autoscaling
```

For a shorter measured run, use `python scripts/verify_cluster.py --autoscaling --load-seconds 180`. The verifier first requires a two-replica baseline, then generates traffic for the selected duration and waits for scale-down. `--concurrency` changes the number of traffic workers (default 64). It checkpoints observations while running and retries transient read failures.

The first command verifies at least two ready Flask replicas, in-cluster DNS, valid/invalid/anonymous database access, restricted database privileges, HTTP round trips, and persistence after deleting and replacing `mongodb-0`. It starts and stops its own port-forward. Run it against this assignment namespace because it deliberately restarts the database Pod and inserts a uniquely identified test document.

The second also waits for Metrics Server, runs 8 minutes of traffic inside the cluster, records HPA status over time, requires actual scale-up above two replicas, checks desired replicas stay between two and five, then waits up to 11 minutes for scale-down to two. Results are saved to `test-results/cluster-results.json`; a failed check produces a nonzero exit code. Total runtime can approach 20 minutes. HTTP load is generated against `/`; database interaction is tested separately so the test does not inflate the collection without bounds.

For manual observation, see [TESTING.md](TESTING.md). Traffic does not guarantee scale-up on every machine: inspect CPU metrics and adjust concurrency if Flask stays below the target. Do not report simulated or expected HPA behavior as measured evidence.

## 6. DNS resolution

Kubernetes configures a Pod's resolver to query the cluster DNS Service (normally CoreDNS). A normal Service gets an A/AAAA record for its virtual ClusterIP. In this namespace, `mongodb` is expanded using resolver search domains; the explicit name is `mongodb.sde-assignment.svc.cluster.local`. Flask reads this host from the ConfigMap, connects on port `27017`, and supplies the application username/password from Secret-backed environment variables with `authSource=flask_db`. Separate driver credential arguments safely handle special characters without manually building a URI.

The Service routes traffic to matching ready MongoDB endpoints. Pod replacement can change a Pod IP while the Service name stays stable. The separate headless Service gives the StatefulSet's Pod a stable name, `mongodb-0.mongodb-headless.sde-assignment.svc.cluster.local`, resolving directly to its Pod IP. `localhost` in a Flask Pod refers to that Pod, so it cannot identify MongoDB in a different Pod. This project assumes Minikube's default `cluster.local` domain.

Reference: [Kubernetes DNS for Services and Pods](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/).

## 7. Requests, limits, and autoscaling

Both application containers have the assignment's exact sample values:

```yaml
resources:
  requests:
    cpu: 200m
    memory: 250M
  limits:
    cpu: 500m
    memory: 500M
```

Requests guide scheduling and CPU shares under contention; limits constrain resource consumption. `200m` means 0.2 CPU; `500m` means 0.5 CPU. A container reaching its CPU limit is throttled. Exceeding a memory limit can trigger an OOM kill and restart. `M` means decimal megabytes: these are exactly 250,000,000 and 500,000,000 bytes, rather than `Mi` values.

The HPA target is average CPU utilization relative to the **request**. Here 70% corresponds to roughly 140m CPU per Flask Pod. Metrics Server supplies these measurements. The HPA periodically estimates desired replicas, honors its tolerance/readiness rules, and bounds the result to 2–5. A 300-second scale-down stabilization window reduces flapping. Reapplying the Deployment's initial `replicas: 2` can briefly reset its scale before HPA reconciles again.

References: [resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/), [HPA behavior](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/).

## 8. Design choices and alternatives

| Choice | Reason and alternative |
| --- | --- |
| Flask Deployment with 2 initial replicas | Stateless replicas can share MongoDB and scale independently. Gunicorn serves the container instead of the development server. |
| Single MongoDB StatefulSet | Stable identity and persistent storage satisfy the local task. A replica set/operator would provide database high availability at greater resource/operational cost. Do not scale this standalone database as though it were a replica set. |
| Explicit static PV and PVC | Makes both required resources visible. `hostPath` is scoped to a single-node Minikube demo; use a CSI-backed StorageClass with StatefulSet claim templates for a multi-node environment. |
| `Retain` reclaim policy | Removing a PVC does not request automatic deletion of its data. This is persistence, not a backup; deleting the Minikube profile can remove the node's storage. |
| Separate normal and headless MongoDB Services | The normal Service is a simple client endpoint; the headless Service supports StatefulSet identity. MongoDB has no NodePort or public load balancer. |
| Flask ClusterIP + port-forward | Reliable local access, including Docker-driver Minikube on Windows. NodePort/Ingress are alternatives for longer-lived access; port-forward selects one Pod and is not the autoscaling load path. |
| Generated Secrets and a database-scoped user | Avoids committing real credentials and prevents Flask from administering MongoDB. Kubernetes Secret encoding alone is not encryption; production use also needs appropriate RBAC and encryption at rest. |
| Separate live and ready probes | A database outage removes Flask from Service endpoints without restarting an otherwise healthy Flask process. |
| Capped WiredTiger cache | A 0.25 GiB cache leaves room under the specified 500M MongoDB memory limit; production resource values should follow measurements. |
| Current pinned Python libraries | The PDF's sample contains formatting damage and old dependency pins. The API contract is preserved using executable Python and pinned resolved dependencies. |

MongoDB initialization scripts run only for a fresh data directory. Updating the Secret does **not** rotate existing MongoDB users; change passwords in MongoDB first, then update the Secret and restart affected Pods. Preserve the original Secret when retaining the volume. The official [MongoDB image documentation](https://hub.docker.com/_/mongo) explains first-run initialization and authentication.

The single-node setup provides application replication and disk persistence within the Minikube node; it does not provide node-level or database high availability. Production alternatives include managed MongoDB/replica sets, CSI storage, TLS, backups, and an ingress with API authentication. Those are outside this assignment's local deployment.

## 9. Optional local development and tests

Create an isolated environment to avoid dependency conflicts with other Python projects and system packages:

```text
python -m venv .venv
```

PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
$env:MONGO_ROOT_PASSWORD = 'choose-a-strong-root-password'
$env:MONGO_APP_PASSWORD = 'choose-a-different-strong-app-password'
docker compose -f compose.yaml -f compose.test.yaml up --build --wait
```

Bash:

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
export MONGO_ROOT_PASSWORD='choose-a-strong-root-password'
export MONGO_APP_PASSWORD='choose-a-different-strong-app-password'
docker compose -f compose.yaml -f compose.test.yaml up --build --wait
```

The base Compose file publishes only Flask; the opt-in test override publishes MongoDB on loopback for host-side integration tests. Run `python scripts/smoke_test.py` to test the containerized API. Run unit and manifest checks with:

```text
python -m pytest -m "not integration" --cov=app --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
```

Set `TEST_MONGODB_URI` to `mongodb://flask_app:URL_ENCODED_APP_PASSWORD@127.0.0.1:27017/flask_db?authSource=flask_db`, then run `python -m pytest -m integration`. Password characters in a URI must be URL encoded. Integration tests use real MongoDB and explicitly skip if that environment variable is absent. They are not replaced by mocks.

To run Flask itself on Windows, stop the Compose Flask service with `docker compose stop flask`, set `MONGODB_HOST=127.0.0.1`, `MONGODB_PORT=27017`, `MONGODB_USERNAME=flask_app`, `MONGODB_PASSWORD` to the app password, and `MONGODB_AUTH_SOURCE=flask_db` in your shell. Run `python -m flask --app app:create_app run --host 127.0.0.1 --port 5000`. Gunicorn runs in the Linux image; the development server supports Windows. `.env.example` documents the variables; the Python app does not auto-load that file.

To refresh dependency pins intentionally, run `pip-compile --strip-extras --output-file requirements.txt requirements.in` and then `pip-compile --strip-extras --output-file requirements-dev.txt requirements-dev.in`. Re-test the Linux image after updating. The included GitHub Actions workflow runs lint, schema/unit checks, a Docker build, real database tests, HTTP checks, and restart persistence; it has not been executed on GitHub from this workspace.

## 10. Troubleshooting and cleanup

| Symptom | Check |
| --- | --- |
| Docker client works but Server is absent | Start/fix Docker Desktop before Minikube. The local authoring machine hit an inference-socket startup error. |
| `ImagePullBackOff` | Confirm the image was built into the same profile, or push the named registry image and configure private credentials. |
| MongoDB auth errors after Secret changes | The old volume retains its original users/passwords; changing environment variables alone cannot rotate them. |
| PVC `Pending` | Inspect PV/PVC names, empty storage class, claimRef, and binding events. This PV is intended for one node. |
| HPA `<unknown>` | Check Metrics Server, `kubectl top pods`, CPU requests, and `kubectl describe hpa flask`. Allow metric collection time. |
| Pod `Pending` / `OOMKilled` | Inspect events and resource availability; retain the assignment values for submission and size production workloads from measurements. |

```text
kubectl --context sde-assignment -n sde-assignment get events --sort-by=.lastTimestamp
kubectl --context sde-assignment -n sde-assignment logs deployment/flask
kubectl --context sde-assignment -n sde-assignment logs statefulset/mongodb
kubectl --context sde-assignment -n sde-assignment describe hpa flask
```

Pause the assignment while preserving the cluster and its data:

```text
minikube --profile sde-assignment stop
```

Resume it with `minikube --profile sde-assignment start`. For Compose, `docker compose down` stops containers while retaining the named volume. Avoid deleting the namespace/PVC if you intend to rerun unchanged: a retained PV may require deliberate rebinding to a newly created claim, and the database still needs its original credentials. Deleting the Minikube profile or removing the Compose volume is a separate, destructive cleanup step and is not performed by these scripts.
