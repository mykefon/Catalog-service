# catalog-service (Vault-injected, Kafka-enabled, .NET 8)

Docker Hub: `docker.io/mykesrun/catalog-service`

## Build & Push (Docker Hub)
docker login -u mykesrun
docker build -t docker.io/mykesrun/catalog-service:0.1.0 apps/catalog-service
docker push docker.io/mykesrun/catalog-service:0.1.0

## Helm values (default to Docker Hub)
- `helm/catalog-service/values.yaml` points to `docker.io/mykesrun/catalog-service:0.1.0`.
- If you make the repo **private**, set:
  imagePullSecrets.enabled: true
  imagePullSecrets.name: regcred
  And create the pull secret:
  kubectl -n apps create secret docker-registry regcred \
    --docker-server=docker.io \
    --docker-username=mykesrun \
    --docker-password='<DOCKER_HUB_TOKEN_OR_PASSWORD>'

## Error pages (NGINX)
- `k8s/ingress/error-pages/*.html` (400/401/404/500)
- `k8s/ingress/error-pages/ingress.yaml` contains annotations to serve them via NGINX Ingress.

## Log/Error collection (Fluent Bit)
- Apply under `platform` namespace:
  kubectl apply -f k8s/logging/fluent-bit/configmap.yaml
  kubectl apply -f k8s/logging/fluent-bit/daemonset.yaml
- By default outputs to stdout. To use Elasticsearch, edit `ConfigMap` output block.

## Vault steps
- Apply policy: `k8s/vault/policy.hcl`
- Create role binding SA→policy (see `k8s/vault/README.md`)
- Put creds at `secret/kafka/catalog-service` (KV v2)

## Deploy
helm upgrade --install catalog-service ./helm/catalog-service -n apps
kubectl -n apps get pods
kubectl -n apps logs deploy/catalog-service -f

Endpoints:
- GET  /healthz
- POST /api/products  (publishes to `catalog.product.created.v1`)
