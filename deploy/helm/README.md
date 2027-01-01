# PaperLens Helm charts

Install both charts in `services-core` alongside the [PaperLens dependencies](../../k8s/README.md). The service name is the Helm release name. The UI uses `http://paperlens-api:8000` by default. Both services are internal ClusterIP services.

## Prepare the API

The chart creates a single [API Secret](paperlens-api/templates/secret.yaml) named `<release>-credentials`. Supply all passwords and API keys yourself. The API does not read the PostgreSQL, Redis, Elasticsearch or Airflow releases' Secrets. Set non-sensitive options such as hostnames under `configmap` in [the API values](paperlens-api/values.yaml).

Create a private file at `$HOME/.config/paperlens/api-secrets.yaml` outside the repository. Fill in the quoted values before installation. Supply the Redis password when Redis uses authentication. To enable tracing, set both Langfuse keys and verify the region in `configmap.LANGFUSE_BASE_URL`.

```yaml
secrets:
  PGPASSWORD: ""
  AIRFLOW_PASSWORD: ""
  ES_PASSWORD: ""
  JINA_API_KEY: ""
  GROQ_API_KEY: ""
  REDIS_PASSWORD: ""
  LANGFUSE_PUBLIC_KEY: ""
  LANGFUSE_SECRET_KEY: ""
```

Use `--set-file secrets.ES_CA_PEM=./es-ca.crt` to include the Elasticsearch CA certificate from the local filesystem in that same Secret. The API mounts only the certificate as a file at `/opt/certs/es-ca.crt`. The other credentials become environment variables.

Keep the chart defaults empty. Files inside the chart directory can be published to Docker Hub. Helm stores supplied values and rendered Secrets in release history. When credentials rotate, update your private file and rerun the upgrade command. The Deployment checksum triggers a rollout.

If your dependency release names differ, override the hostnames under `configmap` in a local values file. Check that the Airflow DAG is available and unpaused. For private images, set `deployment.imagePullSecrets` for the API and `imagePullSecrets` for the UI to a list of existing registry Secret references.

## Install from the checkout

Run from the repository root. Set the image tags to versions published by the API and UI workflows. The example uses their first-run tags. These are independent of the Helm chart version.

```bash
helm upgrade --install paperlens-api deploy/helm/paperlens-api \
  --kube-context paperlens -n services-core --set-string deployment.image.tag=paperlens-api-v1 \
  -f "$HOME/.config/paperlens/api-secrets.yaml" --set-file secrets.ES_CA_PEM=./es-ca.crt --wait
helm upgrade --install paperlens-ui deploy/helm/paperlens-ui \
  --kube-context paperlens -n services-core --set-string image.tag=paperlens-ui-v1 --wait

kubectl --context paperlens -n services-core get deployments,services
kubectl --context paperlens -n services-core port-forward svc/paperlens-ui 7860:7860
```

Open [Chat](http://localhost:7860/chat), [Search](http://localhost:7860/search) or [Context](http://localhost:7860/context). For API docs, forward `svc/paperlens-api 8000:8000` in another terminal and visit [Swagger UI](http://localhost:8000/docs). To expose a service via NodePort instead, set `service.type=NodePort` and optionally `service.nodePort`.

## Publish and install from Docker Hub

The [Helm workflow](../../.github/workflows/helm.yml) publishes both charts on relevant pushes to `main` or manual dispatch. Ensure the Docker Hub repositories `chandradithya/paperlens-api` and `chandradithya/paperlens-ui` exist and the GitHub Actions secret `DOCKERHUB_TOKEN` has write access to both. Container images stay in `chandradithya/services-core`.

The workflow takes the major and minor version from each Chart.yaml and the patch number from the workflow run number. For example, run 1 publishes `0.1.1`. Use the version shown in the workflow log. For private charts, run `helm registry login registry-1.docker.io` first.

```bash
helm upgrade --install paperlens-api oci://registry-1.docker.io/chandradithya/paperlens-api \
  --version 0.1.1 --kube-context paperlens -n services-core --set-string deployment.image.tag=paperlens-api-v1 \
  -f "$HOME/.config/paperlens/api-secrets.yaml" --set-file secrets.ES_CA_PEM=./es-ca.crt --wait
helm upgrade --install paperlens-ui oci://registry-1.docker.io/chandradithya/paperlens-ui \
  --version 0.1.1 --kube-context paperlens -n services-core --set-string image.tag=paperlens-ui-v1 --wait
```
