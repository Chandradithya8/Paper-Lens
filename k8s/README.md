# PaperLens Kubernetes services

These five Helm values files configure the dependencies for PaperLens on Minikube. The commands use the `paperlens` Kubernetes context and the `services-core` namespace. Run them from the repository root. The FastAPI and Gradio deployments are separate.

## Release inventory

| Release | Helm chart | Chart version | Values | Purpose |
|---|---|---|---|---|
| `my-eck-operator` | `elastic/eck-operator` | `3.6.0` | [es-operator.yaml](es-operator.yaml) | Installs the Elastic custom resource definitions and manages Elasticsearch |
| `my-eck-elasticsearch` | `elastic/eck-elasticsearch` | `0.21.0` | [elasticsearch.yaml](elasticsearch.yaml) | Stores paper chunks and embeddings for lexical and vector search |
| `my-postgresql` | `bitnami/postgresql` | `18.12.34` | [postgres.yaml](postgres.yaml) | Stores paper metadata and ingestion status |
| `my-redis` | `bitnami/redis` | `28.3.20` | [redis.yaml](redis.yaml) | Caches query embeddings, retrieved passages and chat responses |
| `my-airflow` | `apache-airflow/airflow` | `1.22.0` | [airflow.yaml](airflow.yaml) | Runs the `ingest_paper` DAG |

Chart versions and application versions are separate. The pinned ECK chart renders Elasticsearch `9.6.0`. The Redis and PostgreSQL charts render image tags of `latest` with these values, so the chart pins alone do not freeze the database binaries. Airflow uses the custom image specified in its values file.

## Before installing

Install Helm and kubectl, start the Minikube cluster, and confirm a default storage class is available. The ECK operator needs permission to install cluster-wide resources. Check for an existing operator and releases first.

```bash
kubectl --context paperlens get nodes
kubectl --context paperlens get storageclass
helm list --kube-context paperlens --all-namespaces

helm repo add apache-airflow https://airflow.apache.org
helm repo add elastic https://helm.elastic.co
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo update apache-airflow elastic bitnami
```

**For an existing cluster**, keep the installed release names and namespaces. If the services already exist, skip the installation section. A second release can conflict with the fixed NodePorts or create separate storage. To change an existing release, review its current values and use `helm upgrade` with the original release name, chart, version, namespace and values file. Preserve existing database credentials when upgrading.

## Fresh installation

### 1. Install the operator, then Elasticsearch

Wait for the operator before creating the Elasticsearch resource. The operator provisions the HTTPS service and certificates asynchronously.

```bash
helm install my-eck-operator elastic/eck-operator --version 3.6.0 \
  --kube-context paperlens -n services-core --create-namespace \
  -f k8s/es-operator.yaml --wait --timeout 10m

helm install my-eck-elasticsearch elastic/eck-elasticsearch --version 0.21.0 \
  --kube-context paperlens -n services-core -f k8s/elasticsearch.yaml

kubectl --context paperlens -n services-core rollout status statefulset/elasticsearch-es-default --timeout=10m
kubectl --context paperlens -n services-core get elasticsearch elasticsearch
kubectl --context paperlens -n services-core describe secret elasticsearch-es-http-certs-public
```

If the StatefulSet has not appeared yet, check the Elasticsearch resource and retry the rollout check. Confirm the Secret lists `ca.crt` before installing Airflow. The scheduler volume requires that exact key. If the public Secret exposes only `tls.crt`, verify it contains the HTTP CA certificate and adjust the volume's `items[].key` accordingly. Keep the mounted filename `es-ca.crt`. See [ECK HTTP certificate management](https://www.elastic.co/docs/deploy-manage/security/k8s-https-settings).

### 2. Install the application database and cache

```bash
helm install my-postgresql bitnami/postgresql --version 18.12.34 \
  --kube-context paperlens -n services-core -f k8s/postgres.yaml --wait --timeout 10m

helm install my-redis bitnami/redis --version 28.3.20 \
  --kube-context paperlens -n services-core -f k8s/redis.yaml --wait --timeout 10m
```

### 3. Install Airflow

Confirm the cluster can pull the custom image and reach the Git repository. The chart runs a separate PostgreSQL instance for Airflow metadata. Keep PaperLens data in `my-postgresql`.

```bash
helm install my-airflow apache-airflow/airflow --version 1.22.0 \
  --kube-context paperlens -n services-core -f k8s/airflow.yaml --wait --timeout 15m
```

## Service addresses

These names follow from the release names above and the supplied values. Confirm the actual names with `kubectl get svc` before configuring clients.

| Service | In-cluster service name | Service port | NodePort |
|---|---|---:|---:|
| PostgreSQL | `my-postgresql` | 5432 | 30032 |
| Redis | `my-redis-master` | 6379 | 30079 |
| Elasticsearch HTTPS | `elasticsearch-es-http` | 9200 | 30092 |
| Airflow API and UI | `my-airflow-api-server` | 8080 | 30080 |

The ECK operator has no PaperLens client endpoint. NodePorts use the node IP. For local development, forward the service ports below in separate terminals. Each command stays in the foreground.

```bash
kubectl --context paperlens -n services-core port-forward svc/my-postgresql 30032:5432
kubectl --context paperlens -n services-core port-forward svc/my-redis-master 30079:6379
kubectl --context paperlens -n services-core port-forward svc/elasticsearch-es-http 30092:9200
kubectl --context paperlens -n services-core port-forward svc/my-airflow-api-server 30080:8080
```

Open [Airflow](http://localhost:30080) after forwarding. Local clients use `localhost` and the left-hand port. Keep the Elasticsearch TLS name below when connecting through a port-forward.

### PaperLens API configuration

The PostgreSQL, Redis and Airflow hostnames in [the environment template](../.env.example) assume different release names. For the releases above, use these in-cluster settings with the default Kubernetes DNS domain.

```dotenv
PGHOST=my-postgresql.services-core.svc.cluster.local
PGPORT=5432
REDIS_HOST=my-redis-master.services-core.svc.cluster.local
REDIS_PORT=6379
AIRFLOW_URL=http://my-airflow-api-server.services-core.svc.cluster.local:8080
ES_URL=https://elasticsearch-es-http.services-core.svc.cluster.local:9200
ES_TLS_NAME=elasticsearch-es-http.services-core.svc
ES_CA_CERT=/opt/certs/es-ca.crt
```

Mount the HTTP CA certificate read-only in the API pod at the configured path. Only the Airflow scheduler mount is defined by these five files. For a local API, use the path to the local certificate instead.

Supply credentials at runtime. With the chart defaults, the PostgreSQL administrator password comes from Secret `my-postgresql`, key `postgres-password`, and the Redis password comes from Secret `my-redis`, key `redis-password`. ECK creates the `elasticsearch-es-elastic-user` Secret for the `elastic` user. Keep passwords and API keys out of Git.

## Airflow ingestion

- The scheduler runs tasks with `LocalExecutor`. Core parallelism is 4 and the API server uses one worker. StatsD, DAG persistence and triggerer persistence are disabled.
- GitSync checks [Paper-Lens](https://github.com/Chandradithya8/Paper-Lens) on `main` every 60 seconds with depth 1. Keep the subpath at `dags` so Airflow discovers [paper_ingestion/ingest_paper.py](../dags/paper_ingestion/ingest_paper.py) and its helpers.
- The image is `chandradithya/services-core:airflow-ingest-3.2.3-v1` with pull policy `IfNotPresent`. The [local Dockerfile](../dags/Dockerfile.airflow) currently uses Airflow `3.2.2`. When publishing a replacement, update the Helm image tag to the exact tag pushed. DAG-only changes arrive through GitSync.
- The scheduler mounts `elasticsearch-es-http-certs-public` at `/opt/airflow/certs/es-ca.crt`. This matches [variables.json](../dags/paper_ingestion/variables.json).

Import the variables JSON in the Airflow UI and configure the following connections. Use cluster addresses because tasks run inside Kubernetes.

| Connection ID | Configuration |
|---|---|
| `paperlens_postgres` | Host `my-postgresql`, port `5432`, database matching `APP_DB`, login and password |
| `paperlens_elasticsearch` | Full HTTPS URL from `ES_URL`, Elasticsearch login and password |
| `paperlens_jina` | Host `https://api.jina.ai/v1/embeddings` and Jina API key in the password field |

Confirm the `ingest_paper` DAG is visible and unpaused before starting the PaperLens API. The API checks Airflow health and DAG availability during startup.

## Capacity and persistence

| Component | CPU request / limit | Memory request / limit | Storage or runtime settings |
|---|---|---|---|
| ECK operator | 100m / 500m | 150Mi / 512Mi | Manages Elasticsearch resources |
| Elasticsearch | 200m / 1 | 1536Mi / 1536Mi | One node, 5Gi ReadWriteOnce claim, 768 MiB JVM heap, memory mapping disabled |
| PostgreSQL | 100m / 500m | 256Mi / 512Mi | Standalone, 2Gi claim |
| Redis | 50m / 200m | 64Mi / 128Mi | Standalone, 1Gi claim, append-only persistence, snapshots disabled |
| Airflow API server | 100m / 1 | 768Mi / 1536Mi | One worker |
| Airflow scheduler | 200m / 1 | 512Mi / 1Gi | Also executes ingestion tasks |
| Airflow DAG processor | 100m / 500m | 256Mi / 512Mi | Parses synchronized DAGs |
| Airflow triggerer | 50m / 300m | 256Mi / 512Mi | Persistence disabled |
| Airflow metadata PostgreSQL | 50m / 300m | 128Mi / 256Mi | Separate from the application database |

The scheduler and DAG processor each have a log groomer sidecar configured for 10m CPU and 32Mi memory requests, with 100m and 128Mi limits. Redis uses `maxmemory 80mb` and `noeviction`. When full, Redis can reject new cache writes until space becomes available. PaperLens logs a warning and continues serving requests.

## Verify the installation

```bash
helm list --kube-context paperlens -n services-core
kubectl --context paperlens -n services-core get pods,svc,pvc
kubectl --context paperlens -n services-core get elasticsearch
kubectl --context paperlens -n services-core get events --sort-by=.metadata.creationTimestamp
```

Check that all five releases show `deployed`, long-running pods are ready, persistent volume claims are bound and Elasticsearch reports at least one available node. Airflow migration jobs can show `Completed`. If a pod stays pending, inspect its events for storage, resource, image pull or missing Secret errors.
