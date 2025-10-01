#!/usr/bin/env python3
"""
Bootstrap (v4, enterprise manifest) for Docker Desktop K8s:
- .NET 8 "catalog-service" (Company.CatalogService)
- Helm chart with Vault Agent Injector (env-file)
- Docker Hub defaults (docker.io/mykesrun/catalog-service)
- Error pages + NGINX ingress example
- Fluent Bit configs
- Vault policy + README
- Root .gitignore

FULL CONTROL FLAGS:
  --force, --clean, --no-backup, --dry-run
MANIFEST FLAGS:
  --manifest-print                 Pretty-print manifest to stdout after run
  --manifest-path <path>           Alternate manifest file (default: .bootstrap_manifest.json)

Manifest schema v1.1:
{
  "version": "1.1",
  "generator": {
    "name": "bootstrap_catalog_service_v4",
    "version": "4.0.0",
    "python": "3.11.x",
    "run_at": "2025-09-27T12:34:56Z",
    "cwd": "...",
    "platform": "Darwin-...-arm64"
  },
  "inputs": { "image_reg": "...", "namespace": "apps", "flags": {...} },
  "environment": { "user": "<omitted>", "hostname": "local", "os": "macOS 14.6", ... },
  "components": [
    {
      "name": "dotnet-app",
      "paths": [
        {"path": "apps/catalog-service/Program.cs", "sha256": "...", "size": 1234,
         "mode": "0644", "created": true, "overwritten": false, "backup": null}
      ]
    },
    ...
  ],
  "files": [  // flat index (same entries as components.paths)
    {"path": "...", "sha256": "...", "size": 123, "mode": "0644", "created": true, ...}
  ],
  "summary": {
    "created": 18, "overwritten": 3, "backed_up": 3, "skipped": 12, "deleted": 0, "dry_run": false
  },
  "previous_manifest": {
    "exists": true, "path": ".bootstrap_manifest.json", "sha256": "...", "clean_invoked": false
  }
}
"""
import argparse, json, os, shutil, sys, time, hashlib, stat, platform
from pathlib import Path

# --------- CONFIG ---------
GEN_NAME = "bootstrap_catalog_service_v4"
GEN_VER  = "4.0.0"

ROOT = Path.cwd()
DEFAULT_MANIFEST = ROOT / ".bootstrap_manifest.json"
BACKUP_DIR = ROOT / ".bootstrap_backups"

# --------- UTIL ---------
def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def ensure_parent(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)

def file_sha256_bytes(b: bytes) -> str:
    h = hashlib.sha256(); h.update(b); return h.hexdigest()

def file_sha256_path(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def mode_str(p: Path) -> str:
    try:
        m = p.stat().st_mode
        return format(stat.S_IMODE(m), "04o")
    except FileNotFoundError:
        return "----"

def backup_file(path: Path, dry_run: bool):
    rel = path.relative_to(ROOT)
    ts   = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / f"{rel}.{ts}.bak"
    ensure_parent(dest)
    if dry_run:
        print(f"[dry-run] backup  {path} -> {dest}")
        return str(dest)
    shutil.copy2(path, dest)
    print(f"[backup]  {path} -> {dest}")
    return str(dest)

def remove_path(path: Path, dry_run: bool):
    if not path.exists(): return False
    if dry_run:
        print(f"[dry-run] delete  {path}")
        return True
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    print(f"[delete]  {path}")
    return True

def load_manifest(path: Path):
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            return None
    return None

def save_manifest(obj: dict, path: Path, dry_run: bool):
    if dry_run:
        print(f"[dry-run] write manifest -> {path}")
        return
    ensure_parent(path)
    path.write_text(json.dumps(obj, indent=2))
    print(f"[manifest] wrote {path}")

# --------- WRITER ---------
class Writer:
    def __init__(self, force=False, backup=True, dry_run=False):
        self.force   = force
        self.backup  = backup
        self.dry_run = dry_run
        self.records = []  # flat file records

    def write_text(self, path: Path, content: str):
        ensure_parent(path)
        exists = path.exists()
        rec = {
            "path": str(path.relative_to(ROOT)),
            "created": False,
            "overwritten": False,
            "backup": None,
            "size": None,
            "mode": None,
            "sha256": None,
        }

        if exists and not self.force:
            print(f"[skip]    {path} (exists; use --force to overwrite)")
            # capture current state for inventory even when skipped
            rec["size"] = path.stat().st_size if path.is_file() else 0
            rec["mode"] = mode_str(path)
            rec["sha256"] = file_sha256_path(path) if path.is_file() else None
            self.records.append(rec)
            return rec

        if exists and self.force and self.backup and path.is_file():
            rec["backup"] = backup_file(path, self.dry_run)

        if self.dry_run:
            print(f"[dry-run] write   {path}")
            # pretend content landed
            data = content.encode("utf-8")
            rec.update({
                "created": (not exists),
                "overwritten": exists,
                "size": len(data),
                "mode": "0644",
                "sha256": file_sha256_bytes(data),
            })
            self.records.append(rec)
            return rec

        # write content
        with open(path, "w", encoding="utf-8") as f:
            f.write(content.strip() + "\n")
        # metadata
        rec["created"] = (not exists)
        rec["overwritten"] = exists
        rec["size"] = path.stat().st_size
        rec["mode"] = mode_str(path)
        rec["sha256"] = file_sha256_path(path) if path.is_file() else None

        print(f"[write]   {path}")
        self.records.append(rec)
        return rec

# --------- CONTENT BLOBS (same as v3; omitted comments to keep script compact) ---------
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
# Node / Python
node_modules/
__pycache__/
*.pyc
# Docker
*.tar
# Helm
charts/
*.tgz
# Terraform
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
"""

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
"""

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
"""

PROGRAM_CS = r'''
using Confluent.Kafka;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using System.Text.Json;

namespace Company.CatalogService;

public record Product(string Id, string Name, decimal Price);

var builder = WebApplication.CreateBuilder(args);
builder.Logging.ClearProviders();
builder.Logging.AddConsole();

var kafkaBootstrap = Environment.GetEnvironmentVariable("Kafka__BootstrapServers") ?? "demo-cluster-kafka-bootstrap.platform:9092";
var kafkaUser      = Environment.GetEnvironmentVariable("Kafka__Sasl__Username");
var kafkaPass      = Environment.GetEnvironmentVariable("Kafka__Sasl__Password");
var securityProto  = Environment.GetEnvironmentVariable("Kafka__SecurityProtocol") ?? "PLAINTEXT";
var saslMech       = Environment.GetEnvironmentVariable("Kafka__Sasl__Mechanism") ?? "PLAIN";
var topic          = Environment.GetEnvironmentVariable("Kafka__Topic") ?? "catalog.product.created.v1";

builder.Services.AddSingleton<IProducer<string, string>>(_ => {
    var cfg = new ProducerConfig { BootstrapServers = kafkaBootstrap, Acks = Acks.All };
    if (!string.Equals(securityProto, "PLAINTEXT", StringComparison.OrdinalIgnoreCase)) {
        cfg.SecurityProtocol = Enum.TryParse<SecurityProtocol>(securityProto, true, out var sp) ? sp : SecurityProtocol.SaslSsl;
        cfg.SaslMechanism = Enum.TryParse<SaslMechanism>(saslMech, true, out var sm) ? sm : SaslMechanism.Plain;
        cfg.SaslUsername = kafkaUser; cfg.SaslPassword = kafkaPass;
        cfg.SslEndpointIdentificationAlgorithm = SslEndpointIdentificationAlgorithm.Https;
    }
    return new ProducerBuilder<string, string>(cfg).Build();
});

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen(c => { c.SwaggerDoc("v1", new() { Title = "catalog-service", Version = "v1" }); });
var app = builder.Build();

app.UseExceptionHandler(errorApp => {
    errorApp.Run(async context => {
        var feature = context.Features.Get<IExceptionHandlerPathFeature>();
        var problem = new ProblemDetails { Status = 500, Title = "Internal Server Error", Detail = feature?.Error.Message ?? "Something went wrong" };
        context.Response.StatusCode = 500; context.Response.ContentType = "application/json";
        await context.Response.WriteAsJsonAsync(problem);
    });
});

app.Use(async (ctx, next) => { ctx.Response.Headers["x-trace-id"] = ctx.TraceIdentifier; await next(); });
app.UseSwagger(); app.UseSwaggerUI();
app.MapGet("/healthz", () => Results.Ok(new { status = "ok" }));

var products = new Dictionary<string, Product>();
app.MapPost("/api/products", async ([FromBody] Product product, IProducer<string, string> producer, ILoggerFactory lf) => {
    var log = lf.CreateLogger("catalog-service");
    if (string.IsNullOrWhiteSpace(product.Id) || string.IsNullOrWhiteSpace(product.Name))
        return Results.BadRequest(new { error = "Id and Name are required." });
    products[product.Id] = product;
    var evt = JsonSerializer.Serialize(new { type = "catalog.product.created", v = 1, ts = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), product });
    await producer.ProduceAsync(topic, new Message<string, string> { Key = product.Id, Value = evt });
    log.LogInformation("Published catalog.product.created.v1 for {Id}", product.Id);
    return Results.Created($"/api/products/{product.Id}", product);
});
app.MapGet("/api/products/{id}", (string id) => products.TryGetValue(id, out var p) ? Results.Ok(p) : Results.NotFound());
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
FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY CatalogService.csproj .
RUN dotnet restore
COPY . .
RUN dotnet publish -c Release -o /out

FROM mcr.microsoft.com/dotnet/aspnet:8.0
WORKDIR /app
COPY --from=build /out .
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080
ENTRYPOINT ["dotnet","Company.CatalogService.dll"]
'''.strip()

APPSETTINGS = {
    "Kafka": {"BootstrapServers": "demo-cluster-kafka-bootstrap.platform:9092", "Topic": "catalog.product.created.v1"}
}

CHART_YAML = r'''
apiVersion: v2
name: catalog-service
type: application
version: 0.1.0
appVersion: "0.1.0"
'''.strip()

VALUES_YAML_TEMPLATE = r'''
image:
  repository: {image_repo}/catalog-service
  tag: "0.1.0"
  pullPolicy: IfNotPresent

imagePullSecrets:
  enabled: false
  name: regcred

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
                set -a; . /vault/secrets/env; set +a
              fi
              exec dotnet Company.CatalogService.dll
          ports:
            - containerPort: 8080
          env:
            - name: ASPNETCORE_ENVIRONMENT
              value: "Production"
          readinessProbe: { httpGet: { path: /healthz, port: 8080 }, initialDelaySeconds: 5 }
          livenessProbe:  { httpGet: { path: /healthz, port: 8080 }, initialDelaySeconds: 10 }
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

VAULT_POLICY_HCL = r'''
path "secret/data/kafka/catalog-service" { capabilities = ["read"] }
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
'''.strip()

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
        Name tail
        Path /var/log/containers/*.log
        Tag  kube.*
        Mem_Buf_Limit 10MB
        Skip_Long_Lines On
        Refresh_Interval 5
    [FILTER]
        Name kubernetes
        Match kube.*
        Kube_URL https://kubernetes.default.svc:443
        Kube_Tag_Prefix kube.var.log.containers.
        Merge_Log On
        Keep_Log Off
    [FILTER]
        Name parser
        Match kube.*
        Key_Name log
        Parser json
        Reserve_Data On
        Preserve_Key On
    [OUTPUT]
        Name stdout
        Match kube.*
  parsers.conf: |
    [PARSER]
      Name json
      Format json
      Time_Key time
      Time_Format %Y-%m-%dT%H:%M:%S
'''.strip()

FLUENTBIT_DS = r'''
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: fluent-bit
  namespace: platform
spec:
  selector: { matchLabels: { app: fluent-bit } }
  template:
    metadata: { labels: { app: fluent-bit } }
    spec:
      serviceAccountName: default
      containers:
        - name: fluent-bit
          image: cr.fluentbit.io/fluent/fluent-bit:2.2.2
          imagePullPolicy: IfNotPresent
          volumeMounts:
            - { name: varlog, mountPath: /var/log }
            - { name: runlog, mountPath: /run/log }
            - { name: cfg,    mountPath: /fluent-bit/etc }
          resources:
            requests: { cpu: 50m, memory: 64Mi }
            limits:   { cpu: 200m, memory: 256Mi }
      volumes:
        - { name: varlog, hostPath: { path: /var/log } }
        - { name: runlog, hostPath: { path: /run/log } }
        - { name: cfg,    configMap: { name: fluent-bit-config } }
'''.strip()

ROOT_README = r'''
# catalog-service (Docker Desktop K8s, Vault-injected, Kafka-enabled, .NET 8)
See README steps in earlier messages. This repo is generated by the v4 bootstrap with enterprise manifest.
'''.strip()

# --------- BUILD LISTS ---------
def targets(image_reg: str, namespace: str):
    values_yaml = VALUES_YAML_TEMPLATE.format(image_repo=image_reg.rstrip("/"))
    return {
        # ignore files
        "ignore": {
            ROOT / ".gitignore": ROOT_GITIGNORE,
            ROOT / "apps" / "catalog-service" / ".dockerignore": APP_DOCKERIGNORE,
            ROOT / "helm" / "catalog-service" / ".helmignore": HELM_HELMIGNORE,
        },
        # dotnet
        "dotnet-app": {
            ROOT / "apps" / "catalog-service" / "Program.cs": PROGRAM_CS,
            ROOT / "apps" / "catalog-service" / "CatalogService.csproj": CSPROJ,
            ROOT / "apps" / "catalog-service" / "Dockerfile": DOCKERFILE,
            ROOT / "apps" / "catalog-service" / "appsettings.json": json.dumps(APPSETTINGS, indent=2),
        },
        # helm
        "helm-chart": {
            ROOT / "helm" / "catalog-service" / "Chart.yaml": CHART_YAML,
            ROOT / "helm" / "catalog-service" / "values.yaml": values_yaml,
            ROOT / "helm" / "catalog-service" / "templates" / "_helpers.tpl": HELPERS_TPL,
            ROOT / "helm" / "catalog-service" / "templates" / "deploy.yaml": DEPLOY_YAML,
            ROOT / "helm" / "catalog-service" / "templates" / "service.yaml": SERVICE_YAML,
            ROOT / "helm" / "catalog-service" / "templates" / "serviceaccount.yaml": SA_YAML,
        },
        # gitops
        "gitops-app": {
            ROOT / "gitops" / "apps" / "catalog-service.yaml":
                ARGO_APP.replace("REPLACE_ME_REPO_URL", "https://example.com/your/repo.git").replace("REPLACE_ME_NAMESPACE", namespace)
        },
        # vault
        "vault": {
            ROOT / "k8s" / "vault" / "policy.hcl": VAULT_POLICY_HCL,
            ROOT / "k8s" / "vault" / "README.md": VAULT_README.replace("REPLACE_ME_NAMESPACE", namespace),
        },
        # ingress + error pages
        "ingress-error-pages": {
            ROOT / "k8s" / "ingress" / "error-pages" / "400.html": ERROR_400,
            ROOT / "k8s" / "ingress" / "error-pages" / "401.html": ERROR_401,
            ROOT / "k8s" / "ingress" / "error-pages" / "404.html": ERROR_404,
            ROOT / "k8s" / "ingress" / "error-pages" / "500.html": ERROR_500,
            ROOT / "k8s" / "ingress" / "error-pages" / "ingress.yaml": INGRESS_SNIPPET,
        },
        # logging
        "logging": {
            ROOT / "k8s" / "logging" / "fluent-bit" / "configmap.yaml": FLUENTBIT_CM,
            ROOT / "k8s" / "logging" / "fluent-bit" / "daemonset.yaml": FLUENTBIT_DS,
        },
        # readme
        "root": {
            ROOT / "README.md": ROOT_README,
        },
    }

# --------- CLEAN ---------
def clean_from_manifest(mpath: Path, dry_run: bool):
    prev = load_manifest(mpath)
    if not prev:
        print("[warn] No previous manifest to clean.")
        return 0
    deleted = 0
    for f in prev.get("files", []):
        p = ROOT / f.get("path", "")
        if remove_path(p, dry_run=dry_run):
            deleted += 1
    # prune empty dirs commonly created
    for p in [
        ROOT / "apps" / "catalog-service",
        ROOT / "helm" / "catalog-service" / "templates",
        ROOT / "helm" / "catalog-service",
        ROOT / "gitops" / "apps",
        ROOT / "gitops",
        ROOT / "k8s" / "vault",
        ROOT / "k8s" / "ingress" / "error-pages",
        ROOT / "k8s" / "ingress",
        ROOT / "k8s" / "logging" / "fluent-bit",
        ROOT / "k8s" / "logging",
        ROOT / "k8s",
        BACKUP_DIR,
    ]:
        try:
            if p.exists() and p.is_dir() and not any(p.iterdir()):
                remove_path(p, dry_run=dry_run)
        except Exception:
            pass
    if not dry_run and mpath.exists():
        mpath.unlink()
        print(f"[delete]  {mpath}")
    return deleted

# --------- MAIN ---------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image-reg", default="docker.io/mykesrun",
                    help="Container registry namespace (default: docker.io/mykesrun)")
    ap.add_argument("--namespace", default="apps",
                    help="Kubernetes namespace where the app runs (default: apps)")
    ap.add_argument("--force", action="store_true", help="Overwrite existing files")
    ap.add_argument("--clean", action="store_true", help="Delete previously generated files before regenerating")
    ap.add_argument("--no-backup", action="store_true", help="Do not create backups when overwriting")
    ap.add_argument("--dry-run", action="store_true", help="Show actions without changing files")
    ap.add_argument("--manifest-print", action="store_true", help="Pretty-print manifest after run")
    ap.add_argument("--manifest-path", default=str(DEFAULT_MANIFEST), help="Path to manifest file")

    args = ap.parse_args()
    manifest_path = Path(args.manifest_path)

    prev_manifest = load_manifest(manifest_path)
    prev_sha = file_sha256_path(manifest_path) if prev_manifest and manifest_path.exists() else None

    # Clean if requested
    deleted = 0
    if args.clean:
        print("[info] --clean requested: removing files recorded in previous manifest")
        deleted = clean_from_manifest(manifest_path, dry_run=args.dry_run)

    writer = Writer(force=args.force, backup=(not args.no_backup), dry_run=args.dry_run)

    # Build target groups
    groups = targets(args.image_reg, args.namespace)

    # Write everything and build component inventory
    components = []
    for cname, mapping in groups.items():
        comp_records = []
        for path, content in mapping.items():
            rec = writer.write_text(path, content)
            comp_records.append(rec)
        components.append({"name": cname, "paths": comp_records})

    # Flatten file list
    flat_files = []
    created = overwritten = backed_up = skipped = 0
    for comp in components:
        for r in comp["paths"]:
            flat_files.append(r)
            if r["created"]: created += 1
            if r["overwritten"]: overwritten += 1
            if r["backup"]: backed_up += 1
            if (not r["created"]) and (not r["overwritten"]): skipped += 1  # e.g., exists+no --force

    manifest = {
        "version": "1.1",
        "generator": {
            "name": GEN_NAME,
            "version": GEN_VER,
            "python": sys.version.split()[0],
            "run_at": now_iso(),
            "cwd": str(ROOT),
            "platform": platform.platform(),
        },
        "inputs": {
            "image_reg": args.image_reg,
            "namespace": args.namespace,
            "flags": {
                "force": args.force, "clean": args.clean,
                "no_backup": args.no_backup, "dry_run": args.dry_run
            }
        },
        "environment": {
            "hostname": platform.node(),
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "components": components,
        "files": flat_files,
        "summary": {
            "created": created,
            "overwritten": overwritten,
            "backed_up": backed_up,
            "skipped": skipped,
            "deleted": deleted,
            "dry_run": args.dry_run
        },
        "previous_manifest": {
            "exists": bool(prev_manifest),
            "path": str(manifest_path),
            "sha256": prev_sha,
            "clean_invoked": args.clean
        }
    }

    # Save manifest
    save_manifest(manifest, manifest_path, dry_run=args.dry_run)

    print("\nDone. Next:")
    print("  1) Follow README.md to prep Docker Desktop K8s.")
    print("  2) Build & push image (or build local).")
    print("  3) Deploy: helm upgrade --install catalog-service ./helm/catalog-service -n", args.namespace)
    if args.manifest_print:
        print("\n===== Manifest =====")
        print(json.dumps(manifest, indent=2))

if __name__ == "__main__":
    main()
