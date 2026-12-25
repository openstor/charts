{{/*
Chart name.
*/}}
{{- define "openstor.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Fully qualified app name.
*/}}
{{- define "openstor.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Chart label value.
*/}}
{{- define "openstor.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Common labels.
*/}}
{{- define "openstor.labels" -}}
helm.sh/chart: {{ include "openstor.chart" . }}
{{ include "openstor.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/*
Selector labels.
*/}}
{{- define "openstor.selectorLabels" -}}
app.kubernetes.io/name: {{ include "openstor.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: server
{{- end -}}

{{/*
S3 listener scheme derived from the TLS setting.
*/}}
{{- define "openstor.scheme" -}}
{{- if .Values.tls.enabled -}}https{{- else -}}http{{- end -}}
{{- end -}}

{{/*
Resolved container image.
*/}}
{{- define "openstor.image" -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) -}}
{{- end -}}

{{/*
Required root credentials Secret.
*/}}
{{- define "openstor.authSecretName" -}}
{{- required "auth.existingSecret is required (Secret with OPENSTOR_ROOT_USER and OPENSTOR_ROOT_PASSWORD)" .Values.auth.existingSecret -}}
{{- end -}}

{{/*
Required TLS Secret.
*/}}
{{- define "openstor.tlsSecretName" -}}
{{- required "tls.existingSecret is required when tls.enabled is true" .Values.tls.existingSecret -}}
{{- end -}}

{{/*
Headless Service name used for all endpoint arguments.
*/}}
{{- define "openstor.headlessServiceName" -}}
{{- printf "%s-headless" (include "openstor.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Fail closed on topologies the server cannot initialize or that would require
resizing an initialized pool.
*/}}
{{- define "openstor.validateTopology" -}}
{{- $replicas := int .Values.server.replicas -}}
{{- $pools := int .Values.server.pools -}}
{{- $drives := int .Values.server.drivesPerNode -}}
{{- if lt $replicas 1 -}}{{- fail "server.replicas must be >= 1" -}}{{- end -}}
{{- if lt $pools 1 -}}{{- fail "server.pools must be >= 1" -}}{{- end -}}
{{- if lt $drives 1 -}}{{- fail "server.drivesPerNode must be >= 1" -}}{{- end -}}
{{- $total := mul (mul $pools $replicas) $drives -}}
{{- if ne $total 1 -}}
{{- $perPool := mul $replicas $drives -}}
{{- $valid := false -}}
{{- range $i := until 13 -}}
{{- $setSize := add $i 4 -}}
{{- if eq (mod $perPool $setSize) 0 -}}
{{- $valid = true -}}
{{- end -}}
{{- end -}}
{{- if not $valid -}}
{{- fail (printf "server.replicas * server.drivesPerNode = %d drives per pool; Erasure requires a set size of 4-16 drives that divides the pool drive count" $perPool) -}}
{{- end -}}
{{- end -}}
{{- end -}}
