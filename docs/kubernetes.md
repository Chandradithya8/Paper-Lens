# Deploy PaperLens on a Kubernetes cluster

[Back to PaperLens](../README.md) · [Configure Airflow](#3-configure-airflow) · [Deploy the API and UI](#5-deploy-the-api-and-ui)

Use this guide for a local or remote Kubernetes cluster. The Helm values assume the `services-core` namespace and the default `cluster.local` DNS suffix. Use the release names below so the API, UI and Airflow can find their dependencies.

## 1. Prepare the cluster

Install Git, kubectl, Helm with OCI support and OpenSSL. Obtain API keys for [Jina](https://jina.ai/) and [Groq](https://console.groq.com/keys). Langfuse is optional. The cluster needs outbound access to GitHub, container registries, arXiv and the model providers.

Run the examples from the repository root in Bash or Zsh. For a fresh checkout, run the following commands.

```bash
git clone https://github.com/Chandradithya8/Paper-Lens.git
cd Paper-Lens
```

<details>
<summary>Optional local cluster setup</summary>

If you do not already have a cluster, [install Minikube](https://minikube.sigs.k8s.io/docs/start/) and a supported driver such as Docker. Adjust the CPU, memory and disk allocations for your host.

```bash
minikube start -p paperlens --cpus=4 --memory=10240 --disk-size=40g
```

To pause this local cluster after testing, run `minikube stop -p paperlens`.

</details>

All Helm and kubectl commands use your current Kubernetes context. Verify the target before installing anything. To switch clusters, run `kubectl config use-context <context-name>` with the name from the first command.

```bash
kubectl config get-contexts
kubectl config current-context
kubectl get nodes
kubectl get storageclass
helm list --all-namespaces
```

Check that a node is ready and a default storage class can provision persistent volumes. The supplied infrastructure values expose fixed NodePorts. On shared clusters, restrict network access and check for port conflicts before installing. The ECK operator requires permission to install cluster-wide resources.

If the dependencies already exist, reuse compatible releases. Verify the service names and export the Elasticsearch CA as described below. Keep the existing Airflow password.

## 2. Deploy the dependencies

The [infrastructure guide](../k8s/README.md) lists resource limits, storage, service names and ports. The release names below match the [API chart defaults](../deploy/helm/paperlens-api/values.yaml). The operator installs cluster-wide resources and must be ready before Elasticsearch.

```bash
helm repo add elastic https://helm.elastic.co
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo add apache-airflow https://airflow.apache.org
helm repo update elastic bitnami apache-airflow

helm install my-eck-operator elastic/eck-operator --version 3.6.0 \
  -n services-core --create-namespace \
  -f k8s/es-operator.yaml --wait --timeout 10m

helm install my-eck-elasticsearch elastic/eck-elasticsearch --version 0.21.0 \
  -n services-core -f k8s/elasticsearch.yaml
helm install my-postgresql bitnami/postgresql --version 18.12.34 \
  -n services-core -f k8s/postgres.yaml --wait --timeout 10m
helm install my-redis bitnami/redis --version 28.3.20 \
  -n services-core -f k8s/redis.yaml --wait --timeout 10m

kubectl -n services-core get elasticsearch,pods,svc,pvc
kubectl -n services-core describe secret elasticsearch-es-http-certs-public
```

Wait for an available Elasticsearch node. Verify that the public certificate Secret lists `ca.crt`. Both the [Airflow scheduler mount](../k8s/airflow.yaml) and the export below use this key. If it differs, check the [ECK certificate instructions](https://www.elastic.co/docs/deploy-manage/security/k8s-https-settings) and update both mappings before proceeding.

Save the public CA outside the checkout. For a new Airflow installation, generate an admin password once and keep the file private. Reuse the existing password if the installation already exists.

```bash
export PL_CONFIG="$HOME/.config/paperlens"
mkdir -p "$PL_CONFIG"
kubectl -n services-core get secret elasticsearch-es-http-certs-public \
  -o go-template='{{index .data "ca.crt" | base64decode}}' > "$PL_CONFIG/es-ca.crt"
openssl x509 -in "$PL_CONFIG/es-ca.crt" -noout -subject -issuer

(umask 077; set -C; openssl rand -hex 24 | tr -d '\n' > "$PL_CONFIG/airflow-password")
helm install my-airflow apache-airflow/airflow --version 1.22.0 \
  -n services-core -f k8s/airflow.yaml \
  --set-file createUserJob.defaultUser.password="$PL_CONFIG/airflow-password" \
  --wait --timeout 15m
```

## 3. Configure Airflow

In a separate terminal, run the following port-forward and open [Airflow](http://localhost:30080). Sign in as `admin` with the configured password.

```bash
kubectl -n services-core port-forward svc/my-airflow-api-server 30080:8080
```

Import [variables.json](../dags/paper_ingestion/variables.json) under **Admin → Variables**. Under **Admin → Connections**, create these three connections. Use the full HTTPS URLs in the Host field for the HTTP connections. The DAG reads these fields directly.

| Connection ID | Host | Other fields |
|---|---|---|
| `paperlens_postgres` | `my-postgresql` | Port `5432`, database/schema `paperlens`, login `postgres`, PostgreSQL password |
| `paperlens_elasticsearch` | `https://elasticsearch-es-http.services-core.svc.cluster.local:9200` | Login `elastic`, Elasticsearch password |
| `paperlens_jina` | `https://api.jina.ai/v1/embeddings` | Jina API key in the password field |

GitSync follows `main` under `dags/` every 60 seconds. If using a fork, change `dags.gitSync.repo` in the Airflow values. **Unpause `ingest_paper` before starting FastAPI.** Wait for API startup before submitting papers. The first startup creates the application database, table and index when missing.

## 4. Configure the API credentials

Create `$HOME/.config/paperlens/api-secrets.yaml` outside the repository with permissions restricted to your account. Fill in the quoted values. Use the same service credentials in Airflow and the API. The application database is separate from Airflow's metadata PostgreSQL instance.

```yaml
secrets:
  PGPASSWORD: ""
  AIRFLOW_PASSWORD: ""
  ES_PASSWORD: ""
  REDIS_PASSWORD: ""
  JINA_API_KEY: ""
  GROQ_API_KEY: ""
  LANGFUSE_PUBLIC_KEY: ""
  LANGFUSE_SECRET_KEY: ""
```

<details>
<summary>Find the generated PostgreSQL, Redis and Elasticsearch passwords</summary>

These commands print credentials. Run them only in a private terminal and keep their output out of logs and Git.

```bash
kubectl -n services-core get secret my-postgresql \
  -o go-template='{{index .data "postgres-password" | base64decode}}{{"\n"}}'
kubectl -n services-core get secret my-redis \
  -o go-template='{{index .data "redis-password" | base64decode}}{{"\n"}}'
kubectl -n services-core get secret elasticsearch-es-elastic-user \
  -o go-template='{{index .data "elastic" | base64decode}}{{"\n"}}'
```

</details>

Leave both Langfuse keys empty to disable tracing. When enabling it, set `configmap.LANGFUSE_BASE_URL` to your project's region. The API chart defaults to Japan. Traces can contain prompts, chat history, passages and answers. Jina receives text for embedding and reranking, and Groq receives the prompts and evidence used for generation.

## 5. Deploy the API and UI

The following commands install the published [API](https://hub.docker.com/r/chandradithya/paperlens-api) and [UI](https://hub.docker.com/r/chandradithya/paperlens-ui) charts. Helm reads the CA from your machine and mounts it inside the API pod. The API chart creates one credential Secret and a ConfigMap. Helm release history also contains the supplied credentials.

```bash
export PL_CONFIG="$HOME/.config/paperlens"
helm upgrade --install paperlens-api oci://registry-1.docker.io/chandradithya/paperlens-api \
  --version 0.1.1 -n services-core \
  -f "$PL_CONFIG/api-secrets.yaml" --set-file secrets.ES_CA_PEM="$PL_CONFIG/es-ca.crt" \
  --wait --timeout 10m

helm upgrade --install paperlens-ui oci://registry-1.docker.io/chandradithya/paperlens-ui \
  --version 0.1.1 -n services-core --wait --timeout 10m

kubectl -n services-core get deployments,pods,svc
```

The UI calls `http://paperlens-api:8000` inside the cluster. If your API release name is `paperlens-api-service`, add `--set-string env.API_BASE_URL=http://paperlens-api-service:8000` to the UI command. For local chart installs, image overrides and upgrades, see the [Helm guide](../deploy/helm/README.md).

## 6. Open PaperLens and verify ingestion

Run each command in a separate terminal. Both services use ClusterIP by default.

```bash
kubectl -n services-core port-forward svc/paperlens-ui 7860:7860
kubectl -n services-core port-forward svc/paperlens-api 8000:8000
```

1. Open [Context](http://localhost:7860/context) and submit `https://arxiv.org/abs/1706.03762`.
2. Wait for **Succeeded**. Open [Search](http://localhost:7860/search) and try `scaled dot-product attention`.
3. In [Chat](http://localhost:7860/chat), ask “Why are attention scores scaled?” Then enable **Agentic mode** and ask “What happens without that scaling?” Check the linked PDF pages.

For command-line checks, run the [API examples](../README.md#test-the-api-with-curl) against the forwarded API.
