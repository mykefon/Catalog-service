{{- define "catalog.labels" -}}
app.kubernetes.io/name: catalog-service
app.kubernetes.io/instance: catalog-service
app.kubernetes.io/component: api
{{- end -}}
{{- define "catalog.selectorLabels" -}}
app.kubernetes.io/name: catalog-service
{{- end -}}
