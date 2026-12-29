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
TLS Secret consumed by the server. In cert-manager mode this is the Certificate
secretName; otherwise it is the user-supplied existingSecret.
*/}}
{{- define "openstor.tlsSecretName" -}}
{{- if and .Values.tls.enabled .Values.tls.certManager.enabled -}}
{{- include "openstor.certificateSecretName" . -}}
{{- else -}}
{{- required "tls.existingSecret is required when tls.enabled is true" .Values.tls.existingSecret -}}
{{- end -}}
{{- end -}}

{{/*
cert-manager Certificate name.
*/}}
{{- define "openstor.certificateName" -}}
{{- default (printf "%s-tls" (include "openstor.fullname" .)) .Values.tls.certManager.certificate.name -}}
{{- end -}}

{{/*
cert-manager Certificate secretName.
*/}}
{{- define "openstor.certificateSecretName" -}}
{{- default (include "openstor.certificateName" .) .Values.tls.certManager.certificate.secretName -}}
{{- end -}}

{{/*
selfSigned issuer, CA certificate, CA secret and CA issuer names.
*/}}
{{- define "openstor.selfSignedIssuerName" -}}
{{- default (printf "%s-selfsigned" (include "openstor.fullname" .)) .Values.tls.certManager.selfSigned.issuerName -}}
{{- end -}}

{{- define "openstor.selfSignedCACertificateName" -}}
{{- default (printf "%s-ca" (include "openstor.fullname" .)) .Values.tls.certManager.selfSigned.ca.name -}}
{{- end -}}

{{- define "openstor.selfSignedCASecretName" -}}
{{- default (include "openstor.selfSignedCACertificateName" .) .Values.tls.certManager.selfSigned.ca.secretName -}}
{{- end -}}

{{- define "openstor.selfSignedCAIssuerName" -}}
{{- default (printf "%s-ca" (include "openstor.fullname" .)) .Values.tls.certManager.selfSigned.caIssuerName -}}
{{- end -}}

{{/*
ACME issuer and account key secret names.
*/}}
{{- define "openstor.acmeIssuerName" -}}
{{- default (printf "%s-acme" (include "openstor.fullname" .)) .Values.tls.certManager.acme.issuerName -}}
{{- end -}}

{{- define "openstor.acmePrivateKeySecretName" -}}
{{- default (printf "%s-acme-account-key" (include "openstor.fullname" .)) .Values.tls.certManager.acme.privateKeySecretRef -}}
{{- end -}}

{{/*
IssuerRef used by the server Certificate.
*/}}
{{- define "openstor.certificateIssuerName" -}}
{{- if .Values.tls.certManager.issuerRef.name -}}
{{- .Values.tls.certManager.issuerRef.name -}}
{{- else if eq .Values.tls.certManager.mode "selfSigned" -}}
{{- include "openstor.selfSignedCAIssuerName" . -}}
{{- else -}}
{{- include "openstor.acmeIssuerName" . -}}
{{- end -}}
{{- end -}}

{{- define "openstor.certificateIssuerKind" -}}
{{- if .Values.tls.certManager.issuerRef.name -}}
{{- default "Issuer" .Values.tls.certManager.issuerRef.kind -}}
{{- else -}}
Issuer
{{- end -}}
{{- end -}}

{{- define "openstor.certificateIssuerGroup" -}}
{{- if .Values.tls.certManager.issuerRef.name -}}
{{- default "cert-manager.io" .Values.tls.certManager.issuerRef.group -}}
{{- else -}}
cert-manager.io
{{- end -}}
{{- end -}}

{{/*
Fail closed on invalid TLS and cert-manager combinations.
*/}}
{{- define "openstor.validateTLS" -}}
{{- $tls := .Values.tls -}}
{{- $cm := $tls.certManager -}}
{{- if $cm.enabled -}}
{{- if not $tls.enabled -}}
{{- fail "tls.certManager.enabled requires tls.enabled=true" -}}
{{- end -}}
{{- if $tls.existingSecret -}}
{{- fail "tls.existingSecret and tls.certManager.enabled are mutually exclusive" -}}
{{- end -}}
{{- $mode := $cm.mode -}}
{{- if not (or (eq $mode "selfSigned") (eq $mode "acme")) -}}
{{- fail (printf "tls.certManager.mode must be selfSigned or acme, got %q" $mode) -}}
{{- end -}}
{{- if not (kindIs "slice" $cm.certificate.dnsNames) -}}
{{- fail "tls.certManager.certificate.dnsNames must be a list of DNS names" -}}
{{- end -}}
{{- if eq (len $cm.certificate.dnsNames) 0 -}}
{{- fail "tls.certManager.certificate.dnsNames must contain at least one DNS name" -}}
{{- end -}}
{{- if $cm.issuerRef.name -}}
{{- $kind := default "Issuer" $cm.issuerRef.kind -}}
{{- if not (or (eq $kind "Issuer") (eq $kind "ClusterIssuer")) -}}
{{- fail "tls.certManager.issuerRef.kind must be Issuer or ClusterIssuer" -}}
{{- end -}}
{{- else if eq $mode "acme" -}}
{{- if not $cm.acme.createIssuer -}}
{{- fail "tls.certManager.issuerRef.name is required when tls.certManager.acme.createIssuer is false" -}}
{{- end -}}
{{- if not $cm.acme.email -}}
{{- fail "tls.certManager.acme.email is required when tls.certManager.acme.createIssuer is true" -}}
{{- end -}}
{{- if not $cm.acme.server -}}
{{- fail "tls.certManager.acme.server is required when tls.certManager.acme.createIssuer is true" -}}
{{- end -}}
{{- else -}}
{{- if not $cm.selfSigned.createIssuer -}}
{{- fail "tls.certManager.issuerRef.name is required when tls.certManager.selfSigned.createIssuer is false" -}}
{{- end -}}
{{- end -}}
{{- else -}}
{{- if and $tls.enabled (not $tls.existingSecret) -}}
{{- fail "tls.existingSecret is required when tls.enabled is true" -}}
{{- end -}}
{{- end -}}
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
