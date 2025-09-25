# Allows read of the service-specific Kafka creds (KV v2)
path "secret/data/kafka/catalog-service" {
  capabilities = ["read"]
}
