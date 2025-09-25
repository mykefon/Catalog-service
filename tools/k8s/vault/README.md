# Vault wiring for `catalog-service`

1) Enable Kubernetes auth (once per cluster):
   vault auth enable kubernetes
   vault write auth/kubernetes/config kubernetes_host="$KUBERNETES_PORT_443_TCP_ADDR"

2) Create policy:
   vault policy write catalog-service k8s/vault/policy.hcl

3) Bind K8s ServiceAccount -> policy via role:
   vault write auth/kubernetes/role/catalog-service \
     bound_service_account_names=catalog-service \
     bound_service_account_namespaces=apps \
     policies=catalog-service \
     ttl=24h

4) Put Kafka creds (KV v2) at `secret/kafka/catalog-service`:
   vault kv put secret/kafka/catalog-service \
     bootstrap="demo-cluster-kafka-bootstrap.platform:9092" \
     security_protocol="PLAINTEXT" \
     sasl_mechanism="PLAIN" \
     topic="catalog.product.created.v1"
   # For SASL/SSL also include: username=..., password=...

5) Ensure Vault Agent Injector is installed in the cluster/namespace.
