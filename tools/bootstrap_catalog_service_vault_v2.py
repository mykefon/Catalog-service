#!/usr/bin/env python3
"""
Bootstrap a .NET 8 Kafka-producing service wired to HashiCorp Vault (env injection via Vault Agent),
targeting Docker Desktop's Kubernetes (not Minikube).

Creates (without overwriting existing files):
  - apps/catalog-service/ (Program.cs, CatalogService.csproj, Dockerfile, appsettings.json, .dockerignore)
  - helm/catalog-service/ (Chart.yaml, values.yaml, .helmignore, templates/* with Vault injector + optional imagePullSecret)
  - gitops/apps/catalog-service.yaml (Argo CD Application placeholder)
  - k8s/vault/{policy.hcl, README.md} (Vault policy + steps)
  - k8s/ingress/error-pages/{400,401,404,500}.html + ingress.yaml (custom error pages via NGINX)
  - k8s/logging/fluent-bit/{configmap.yaml, daemonset.yaml} (simple cluster log collection)
  - .gitignore (root)
  - README.md (manual steps for Docker Desktop K8s)

Run from repo root:
  python3 tools/bootstrap_catalog_service_vault.py [--image-reg docker.io/mykesrun] [--namespace apps]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path.cwd()


def write(path: Path, content: str) -> None:
    """
    Create parent directories, write content if file doesn't already exist.
    Adds a trailing newline and uses UTF-8.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        print(f"[i] Exists, skipping: {path}")
        return
    path.write_text(content.rstrip() + "\n", encoding="utf-8")
    print(f"[+] Wrote {path}")


def write_json(path: Path, obj: Any) -> None:
    write(path, json.dumps(obj, indent=2))


# ---------- ignore files ----------
ROOT_GITIGNORE = r"""
# OS / Editor
.DS_Store
Thumbs.db
*.swp
.idea/
.vscode/
*.code-workspace

# Git
*.orig

# Build artifacts
dist/
build/
out/
bin/
obj/
*.tgz
*.zip

# Node / Python misc
node_modules/
__pycache__/
*.pyc

# Docker
*.tar

# Helm
charts/
*.tgz

# Terraform (if added later)
.terraform/
terraform.tfstate*
crash.log

# Dotnet
*.user
*.suo
*.cache
*.pdb
*.mdb
*.pidb
*.svclog
_ReSharper*/
*.ncrunch*
*.ndproj
*.sln.docstates
""".strip()

APP_DOCKERIGNORE = r"""
**/bin
**/obj
.git
.gitignore
.vscode
.idea
Dockerfile
*.md
*.csproj.user
*.suo
*.user
*.swp
""".strip()

HELM_HELMIGNORE = r"""
*.swp
*.bak
*.tmp
.DS_Store
.git/
.idea/
.vscode/
*.tgz
charts/
""".strip()

# ---------- .NET app ----------
PROGRAM_CS = r'''
using Confluent.Kafka;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using System.Text.Json;

namespace Company.CatalogService;

public record Product(string Id, string Name, decimal Price);

var builder = WebApplication.CreateBuilder(args);

// Structured console logging
builder.Logging.ClearProviders();
builder.Logging.AddConsole();

// Kafka config from env (Vault-injected)
var kafkaBootstrap = Environment.GetEnvironmentVariable("Kafka__BootstrapServers") ?? "demo-cluster-kafka-bootstrap.platform:9092";
var kafkaUser      = Environment.GetEnvironmentVariable("Kafka__Sasl__Username");
var kafkaPass      = Environment.GetEnvironmentVariable("Kafka__Sasl__Password");
var securityProto  = Environment.GetEnvironmentVariable("Kafka__SecurityProtocol") ?? "PLAINTEXT";
var saslMech       = Environment.GetEnvironmentVariable("Kafka__Sasl__Mechanism") ?? "PLAIN";
var topic          = Environment.GetEnvironmentVariable("Kafka__Topic") ?? "catalog.product.created.v1";

builder.Services.AddSingleton<IProducer<string, string>>(_ => {
    var cfg = new ProducerConfig {
        BootstrapServers = kafkaBootstrap,
        Acks = Acks.All,
    };
    if (!string.Equals(securityProto, "PLAINTEXT", StringComparison.OrdinalIgnoreCase)) {
        cfg.SecurityProtocol = Enum.TryParse<SecurityProtocol>(securityProto, true, out var sp) ? sp : SecurityProtocol.SaslSsl;
        cfg.SaslMechanism = Enum.TryParse<SaslMechanism>(saslMech, true, out var sm) ? sm : SaslMechanism.Plain;
        cfg.SaslUsername = kafkaUser;
        cfg.SaslPassword = kafkaPass;
        cfg.SslEndpointIdentificationAlgorithm = SslEndpointIdentificationAlgorithm.Https;
    }
    return new ProducerBuilder<string, string>(cfg).Build();
});

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c => {
    c.SwaggerDoc("v1", new() { Title = "catalog-service", Version = "v1" });
});

var app = builder.Build();

// Global 500 handler
app.UseExceptionHandler(errorApp => {
    errorApp.Run(async context => {
        var feature = context.Features.Get<IExceptionHandlerPathFeature>();
        var problem = new ProblemDetails {
            Status = 500,
            Title  = "Internal Server Error",
            Detail = feature?.Error.Message ?? "Something went wrong"
        };
        context.Response.StatusCode = 500;
        context.Response.ContentType = "application/json";
        await context.Response.WriteAsJsonAsync(problem);
    });
});

// Simple trace header
app.Use(async (ctx, next) => {
    ctx.Response.Headers["x-trace-id"] = ctx.TraceIdentifier;
    await next();
});

app.UseSwagger();
app.UseSwaggerUI();

app.MapGet("/healthz", () => Results.Ok(new { status = "ok" }));

var products = new Dictionary<string, Product>();

// Create product -> publish event to Kafka
app.MapPost("/api/products", async ([FromBody] Product product,
                                    IProducer<string, string> producer,
                                    ILoggerFactory lf) =>
{
    var log = lf.CreateLogger("catalog-service");
    if (string.IsNullOrWhiteSpace(product.Id) || string.IsNullOrWhiteSpace(product.Name))
        return Results.BadRequest(new { error = "Id and Name are required." });

    products[product.Id] = product;

    var evt = JsonSerializer.Serialize(new {
        type = "catalog.product.created",
        v    = 1,
        ts   = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
        product
    });

    await producer.ProduceAsync(topic, new Message<string, string> { Key = product.Id, Value = evt });
    log.LogInformation("Published catalog.product.created.v1 for {Id}", product.Id);

    return Results.Created($"/api/products/{product.Id}", product);
});

app.MapGet("/api/products/{id}", (string id) =>
    products.TryGetValue(id, out var p) ? Results.Ok(p) : Results.NotFound()
);

app.Run();
'''.strip()

CSPROJ = r'''
<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <InvariantGlobalization>true</InvariantGlobalization>
    <RootNamespace>Company.CatalogService</RootNamespace>
    <AssemblyName>Company.CatalogService</AssemblyName>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Confluent.Kafka" Version="2.4.0" />
    <PackageReference Include="Swashbuckle.AspNetCore" Version="6.6.2" />
  </ItemGroup>
</Project>
'''.strip()

DOCKERFILE = r'''
# Build
FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY CatalogService.csproj .
RUN dotnet restore
COPY . .
RUN dotnet publish -c Release -o /out

# Run
FROM mcr.microsoft.com/dotnet/aspnet:8.0
WORKDIR /app
COPY --from=build /out .
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080
ENTRYPOINT ["dotnet","Company.CatalogService.dll"]
'''.strip()

APPSETTINGS = {"Kafka": {"BootstrapServers": "demo-cluster-kafka-bootstrap.platform:9092", "Topic": "catalog.product.created.v1"}}

# ---------- Helm chart ----------
CHART_YAML = r'''
apiVersion: v2
name: catalog-service
type: application
version: 0.1.0
appVersion: "0.1.0"
'''.strip()

VALUES_YAML = r'''
image:
  repository: docker.io/mykesrun/catalog-service
  tag: "0.1.0"
  pullPolicy: IfNotPresent

imagePullSecrets:
  enabled: false
  name: regcred  # set enabled:true and create this secret if your Docker Hub repo is private

replicaCount: 1

service:
  type: ClusterIP
  port: 8080

vault:
  role: "catalog-service"
  secretPath: "secret/data/kafka/catalog-service"
'''.strip()

HELPERS_TPL = r'''
{{- define "catalog.labels" -}}
app.kubernetes.io/name: catalog-service
app.kubernetes.io/instance: catalog-service
app.kubernetes.io/component: api
{{- end -}}
{{- define "catalog.selectorLabels" -}}
app.kubernetes.io/name: catalog-service
{{- end -}}
'''.strip()

DEPLOY_YAML = r'''
apiVersion: apps/v1
kind: Deployment
metadata:
  name: catalog-service
  labels:
    {{- include "catalog.labels" . | nindent 4 }}
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      {{- include "catalog.selectorLabels" . | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "catalog.selectorLabels" . | nindent 8 }}
      annotations:
        # ---- Vault Agent Injector (env-file template) ----
        vault.hashicorp.com/agent-inject: "true"
        vault.hashicorp.com/role: "{{ .Values.vault.role }}"
        vault.hashicorp.com/agent-inject-secret-kafka: "{{ .Values.vault.secretPath }}"
        vault.hashicorp.com/agent-inject-template-kafka: |
          {{`{{- with secret "`}}{{ .Values.vault.secretPath }}{{`" -}}`}}
          Kafka__BootstrapServers={{`{{ .Data.data.bootstrap }}`}}
          Kafka__Sasl__Username={{`{{ .Data.data.username | default "" }}`}}
          Kafka__Sasl__Password={{`{{ .Data.data.password | default "" }}`}}
          Kafka__SecurityProtocol={{`{{ .Data.data.security_protocol | default "PLAINTEXT" }}`}}
          Kafka__Sasl__Mechanism={{`{{ .Data.data.sasl_mechanism | default "PLAIN" }}`}}
          Kafka__Topic={{`{{ .Data.data.topic | default "catalog.product.created.v1" }}`}}
          {{`{{- end }}`}}
        vault.hashicorp.com/agent-inject-file-kafka: "env"
        vault.hashicorp.com/agent-pre-populate-only: "true"
    spec:
      serviceAccountName: catalog-service
      {{- if .Values.imagePullSecrets.enabled }}
      imagePullSecrets:
        - name: {{ .Values.imagePullSecrets.name | quote }}
      {{- end }}
      containers:
        - name: app
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
          imagePullPolicy: {{ .Values.image.pullPolicy }}
          command: ["/bin/sh","-lc"]
          args:
            - |
              if [ -f /vault/secrets/env ]; then
                set -a
                . /vault/secrets/env
                set +a
              fi
              exec dotnet Company.CatalogService.dll
          ports:
            - containerPort: 8080
          env:
            - name: ASPNETCORE_ENVIRONMENT
              value: "Production"
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 5
          livenessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 10
'''.strip()

SERVICE_YAML = r'''
apiVersion: v1
kind: Service
metadata:
  name: catalog-service
  labels:
    {{- include "catalog.labels" . | nindent 4 }}
spec:
  selector:
    {{- include "catalog.selectorLabels" . | nindent 4 }}
  ports:
    - port: {{ .Values.service.port }}
      targetPort: 8080
      protocol: TCP
'''.strip()

SA_YAML = r'''
apiVersion: v1
kind: ServiceAccount
metadata:
  name: catalog-service
'''.strip()

# ---------- GitOps app placeholder ----------
ARGO_APP = r'''
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: catalog-service
  namespace: argocd
spec:
  project: default
  source:
    repoURL: REPLACE_ME_REPO_URL
    targetRevision: main
    path: helm/catalog-service
  destination:
    server: https://kubernetes.default.svc
    namespace: REPLACE_ME_NAMESPACE
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
'''.strip()

# ---------- Vault policy & notes ----------
VAULT_POLICY_HCL = r'''
# Allows read of the service-specific Kafka creds (KV v2)
path "secret/data/kafka/catalog-service" {
  capabilities = ["read"]
}
'''.strip()

VAULT_README = r'''
# Vault wiring for `catalog-service` (Docker Desktop K8s)

1) Enable Kubernetes auth (once per cluster):
   vault auth enable kubernetes
   vault write auth/kubernetes/config kubernetes_host="$KUBERNETES_PORT_443_TCP_ADDR"

2) Create policy:
   vault policy write catalog-service k8s/vault/policy.hcl

3) Bind K8s ServiceAccount -> policy via role:
   vault write auth/kubernetes/role/catalog-service \
     bound_service_account_names=catalog-service \
     bound_service_account_namespaces=REPLACE_ME_NAMESPACE \
     policies=catalog-service \
     ttl=24h

4) Put Kafka creds (KV v2) at `secret/kafka/catalog-service`:
   vault kv put secret/kafka/catalog-service \
     bootstrap="demo-cluster-kafka-bootstrap.platform:9092" \
     security_protocol="PLAINTEXT" \
     sasl_mechanism="PLAIN" \
     topic="catalog.product.created.v1"
   # For SASL/SSL also include: username=..., password=...

5) Ensure Vault Agent Injector is installed in the `platform` namespace.
'''.strip()

# ---------- Error pages + Ingress ----------
ERROR_400 = "<html><body><h1>400 - Bad Request</h1><p>Your request couldn’t be understood.</p></body></html>"
ERROR_401 = "<html><body><h1>401 - Unauthorized</h1><p>Please authenticate to continue.</p></body></html>"
ERROR_404 = "<html><body><h1>404 - Not Found</h1><p>The resource you’re after has moved or never existed.</p></body></html>"
ERROR_500 = "<html><body><h1>500 - Internal Server Error</h1><p>We hit a snag—try again later.</p></body></html>"

INGRESS_SNIPPET = r'''
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: catalog-service
  annotations:
    kubernetes.io/ingress.class: nginx
    nginx.ingress.kubernetes.io/custom-http-errors: "400,401,404,500"
    nginx.ingress.kubernetes.io/server-snippet: |
      error_page 400 = /errorpages/400.html;
      error_page 401 = /errorpages/401.html;
      error_page 404 = /errorpages/404.html;
      error_page 500 = /errorpages/500.html;
spec:
  rules:
    - host: catalog-service.local
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: catalog-service
                port:
                  number: 8080
'''.strip()

# ---------- Fluent Bit (logs) ----------
FLUENTBIT_CM = r'''
apiVersion: v1
kind: ConfigMap
metadata:
  name: fluent-bit-config
  namespace: platform
data:
  fluent-bit.conf: |
    [SERVICE]
        Parsers_File    parsers.conf
        Daemon          Off
        Log_Level       info

    [INPUT]
        Name              tail
        Path              /var/log/containers/*.log
        Tag               kube.*
        Mem_Buf_Limit     10MB
        Skip_Long_Lines   On
        Refresh_Interval  5

    [FILTER]
        Name                kubernetes
        Match               kube.*
        Kube_URL            https://kubernetes.default.svc:443
        Kube_Tag_Prefix     kube.var.log.containers.
        Merge_Log           On
        Keep_Log            Off

    [FILTER]
        Name    parser
        Match   kube.*
        Key_Name log
        Parser  json
        Reserve_Data On
        Preserve_Key  On

    [OUTPUT]
        Name  stdout
        Match kube.*

  parsers.conf: |
    [PARSER]
        Name        json
        Format      json
        Time_Key    time
        Time_Format %Y-%m-%dT%H:%M:%S
'''.strip()

FLUENTBIT_DS = r'''
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: fluent-bit
  namespace: platform
spec:
  selector:
    matchLabels:
      app: fluent-bit
  template:
    metadata:
      labels:
        app: fluent-bit
    spec:
      serviceAccountName: default
      containers:
        - name: fluent-bit
          image: cr.fluentbit.io/fluent/fluent-bit:2.2.2
          imagePullPolicy: IfNotPresent
          volumeMounts:
            - name: varlog
              mountPath: /var/log
            - name: runlog
              mountPath: /run/log
            - name: cfg
              mountPath: /fluent-bit/etc
          resources:
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              cpu: 200m
              memory: 256Mi
      volumes:
        - name: varlog
          hostPath: { path: /var/log }
        - name: runlog
          hostPath: { path: /run/log }
        - name: cfg
          configMap:
            name: fluent-bit-config
'''.strip()

# ---------- README for Docker Desktop K8s ----------
ROOT_README = r'''
# catalog-service (Docker Desktop K8s, Vault-injected, Kafka-enabled, .NET 8)

**This repo targets Docker Desktop's Kubernetes (not Minikube).**

## 0) Prereqs (once)
- Docker Desktop → Settings → **Resources**: 6 CPUs / 12–16 GB RAM
- Docker Desktop → Settings → **Kubernetes**: Enable Kubernetes
- Install: kubectl, Helm, .NET 8 SDK

## 1) Namespaces
kubectl create ns platform
kubectl create ns apps

## 2) Ingress controller (NGINX)
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm repo update
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx -n platform
kubectl -n platform rollout status deploy/ingress-nginx-controller

## 3) Vault (dev) + Injector
helm repo add hashicorp https://helm.releases.hashicorp.com
helm upgrade --install vault hashicorp/vault -n platform \
  --set server.dev.enabled=true \
  --set injector.enabled=true
kubectl -n platform rollout status deploy/vault
kubectl -n platform rollout status deploy/vault-agent-injector

# K8s auth + policy + role
kubectl -n platform exec deploy/vault -- vault auth enable kubernetes
kubectl -n platform exec deploy/vault -- \
  sh -lc 'vault write auth/kubernetes/config kubernetes_host="$KUBERNETES_PORT_443_TCP_ADDR"'
kubectl -n platform exec deploy/vault -- \
  sh -lc 'cat >/tmp/policy.hcl <<EOF
path "secret/data/kafka/catalog-service" { capabilities = ["read"] }
EOF
vault policy write catalog-service /tmp/policy.hcl'
kubectl -n platform exec deploy/vault -- \
  vault write auth/kubernetes/role/catalog-service \
    bound_service_account_names=catalog-service \
    bound_service_account_namespaces=apps \
    policies=catalog-service ttl=24h

# Put Kafka connection values
kubectl -n platform exec deploy/vault -- \
  vault kv put secret/kafka/catalog-service \
    bootstrap="demo-cluster-kafka-bootstrap.platform:9092" \
    security_protocol="PLAINTEXT" sasl_mechanism="PLAIN" \
    topic="catalog.product.created.v1"

## 4) Kafka (Strimzi) single-broker + topic
helm repo add strimzi https://strimzi.io/charts/
helm upgrade --install strimzi-kafka strimzi/strimzi-kafka-operator -n platform
kubectl -n platform rollout status deploy/strimzi-cluster-operator
kubectl -n platform apply -f - <<'YAML'
apiVersion: kafka.strimzi.io/v1beta2
kind: Kafka
metadata: { name: demo-cluster }
spec:
  kafka:
    replicas: 1
    listeners: [{ name: plain, port: 9092, type: internal, tls: false }]
    storage: { type: ephemeral }
    config:
      offsets.topic.replication.factor: 1
      transaction.state.log.replication.factor: 1
      transaction.state.log.min.isr: 1
  zookeeper: { replicas: 1, storage: { type: ephemeral } }
  entityOperator: { topicOperator: {}, userOperator: {} }
---
apiVersion: kafka.strimzi.io/v1beta2
kind: KafkaTopic
metadata:
  name: catalog.product.created.v1
  labels: { strimzi.io/cluster: demo-cluster }
spec: { partitions: 3, replicas: 1 }
YAML

## 5) Build the image
# Option A: Docker Hub (default values point here)
docker login -u mykesrun
docker build -t docker.io/mykesrun/catalog-service:0.1.0 apps/catalog-service
docker push docker.io/mykesrun/catalog-service:0.1.0

# Option B: local only (no push)
# docker build -t catalog-service:dev apps/catalog-service
# then set image.repository: catalog-service, image.tag: dev in values.yaml

## 6) Deploy the chart
helm upgrade --install catalog-service ./helm/catalog-service -n apps
kubectl -n apps rollout status deploy/catalog-service

## 7) Test
kubectl -n apps port-forward svc/catalog-service 8080:8080
curl -s localhost:8080/healthz
curl -sX POST localhost:8080/api/products -H 'Content-Type: application/json' \
  -d '{"id":"p1","name":"Pen","price":1.99}'

## 8) (Optional) Ingress with custom error pages
sudo sh -c 'echo "127.0.0.1 catalog-service.local" >> /etc/hosts'
kubectl apply -f k8s/ingress/error-pages/ingress.yaml
curl http://catalog-service.local/healthz

## 9) Logs
kubectl -n apps logs deploy/catalog-service -f
# Cluster-wide: apply Fluent Bit
kubectl apply -f k8s/logging/fluent-bit/configmap.yaml
kubectl apply -f k8s/logging/fluent-bit/daemonset.yaml
'''.strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--image-reg",
        default="docker.io/mykesrun",
        help="Container registry namespace (default: docker.io/mykesrun)",
    )
    ap.add_argument("--namespace", default="apps", help="Kubernetes namespace for app")
    args = ap.parse_args()

    # ignore files
    write(ROOT / ".gitignore", ROOT_GITIGNORE)
    write(ROOT / "apps" / "catalog-service" / ".dockerignore", APP_DOCKERIGNORE)
    write(ROOT / "helm" / "catalog-service" / ".helmignore", HELM_HELMIGNORE)

    # app
    write(ROOT / "apps" / "catalog-service" / "Program.cs", PROGRAM_CS)
    write(ROOT / "apps" / "catalog-service" / "CatalogService.csproj", CSPROJ)
    write(ROOT / "apps" / "catalog-service" / "Dockerfile", DOCKERFILE)
    write_json(ROOT / "apps" / "catalog-service" / "appsettings.json", APPSETTINGS)

    # helm
    write(ROOT / "helm" / "catalog-service" / "Chart.yaml", CHART_YAML)
    values = VALUES_YAML.replace("docker.io/mykesrun", args.image_reg.rstrip("/"))
    write(ROOT / "helm" / "catalog-service" / "values.yaml", values)
    write(ROOT / "helm" / "catalog-service" / "templates" / "_helpers.tpl", HELPERS_TPL)
    write(ROOT / "helm" / "catalog-service" / "templates" / "deploy.yaml", DEPLOY_YAML)
    write(ROOT / "helm" / "catalog-service" / "templates" / "service.yaml", SERVICE_YAML)
    write(ROOT / "helm" / "catalog-service" / "templates" / "serviceaccount.yaml", SA_YAML)

    # gitops placeholder
    argo = ARGO_APP.replace("REPLACE_ME_REPO_URL", "https://example.com/your/repo.git").replace(
        "REPLACE_ME_NAMESPACE", args.namespace
    )
    write(ROOT / "gitops" / "apps" / "catalog-service.yaml", argo)

    # vault
    write(ROOT / "k8s" / "vault" / "policy.hcl", VAULT_POLICY_HCL)
    write(
        ROOT / "k8s" / "vault" / "README.md",
        VAULT_README.replace("REPLACE_ME_NAMESPACE", args.namespace),
    )

    # error pages + ingress
    write(ROOT / "k8s" / "ingress" / "error-pages" / "400.html", ERROR_400)
    write(ROOT / "k8s" / "ingress" / "error-pages" / "401.html", ERROR_401)
    write(ROOT / "k8s" / "ingress" / "error-pages" / "404.html", ERROR_404)
    write(ROOT / "k8s" / "ingress" / "error-pages" / "500.html", ERROR_500)
    write(ROOT / "k8s" / "ingress" / "error-pages" / "ingress.yaml", INGRESS_SNIPPET)

    # logging
    write(ROOT / "k8s" / "logging" / "fluent-bit" / "configmap.yaml", FLUENTBIT_CM)
    write(ROOT / "k8s" / "logging" / "fluent-bit" / "daemonset.yaml", FLUENTBIT_DS)

    # readme
    write(ROOT / "README.md", ROOT_README)

    print("\nDone. Next:")
    print("  1) Follow README.md for Docker Desktop K8s setup (Ingress NGINX, Vault, Strimzi).")
    print("  2) Build & push image to Docker Hub, or build local and adjust values.yaml.")
    print("  3) helm upgrade --install catalog-service ./helm/catalog-service -n", args.namespace)


if __name__ == "__main__":
    main()
