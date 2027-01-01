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
Dedicated Console Service and Ingress name.
*/}}
{{- define "openstor.consoleServiceName" -}}
{{- printf "%s-console" (include "openstor.fullname" .) | trunc 63 | trimSuffix "-" -}}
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
IssuerRef used by the server Certificate.
*/}}
{{- define "openstor.certificateIssuerName" -}}
{{- if .Values.tls.certManager.issuerRef.name -}}
{{- .Values.tls.certManager.issuerRef.name -}}
{{- else -}}
{{- include "openstor.selfSignedCAIssuerName" . -}}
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
{{- if ne $mode "selfSigned" -}}
{{- fail (printf "tls.certManager.mode must be selfSigned; internal ACME is not supported, got %q" $mode) -}}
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
Fail closed on an inaccessible or insecure Console configuration.
*/}}
{{- define "openstor.validateConsole" -}}
{{- $console := .Values.console -}}
{{- if and $console.ingress.enabled (not $console.enabled) -}}
{{- fail "console.ingress.enabled requires console.enabled=true" -}}
{{- end -}}
{{- if $console.enabled -}}
{{- if not $console.publicURL -}}
{{- fail "console.publicURL is required when console.enabled=true" -}}
{{- end -}}
{{- if not $console.s3PublicURL -}}
{{- fail "console.s3PublicURL is required when console.enabled=true" -}}
{{- end -}}
{{- if $console.ingress.enabled -}}
{{- if or (not (kindIs "slice" $console.ingress.hosts)) (eq (len $console.ingress.hosts) 0) -}}
{{- fail "console.ingress.hosts must contain a non-empty host with at least one non-empty path" -}}
{{- end -}}
{{- range $host := $console.ingress.hosts -}}
{{- if or (not $host.host) (not (kindIs "slice" $host.paths)) (eq (len $host.paths) 0) -}}
{{- fail "console.ingress.hosts must contain a non-empty host with at least one non-empty path" -}}
{{- end -}}
{{- range $path := $host.paths -}}
{{- if not $path.path -}}
{{- fail "console.ingress.hosts must contain a non-empty host with at least one non-empty path" -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- $consolePort := int $console.port -}}
{{- if or (lt $consolePort 1) (gt $consolePort 65535) -}}
{{- fail "console.port must be between 1 and 65535" -}}
{{- end -}}
{{- if eq $consolePort (int $.Values.server.port) -}}
{{- fail "console.port must differ from server.port" -}}
{{- end -}}
{{- $sessionDuration := int $console.sessionDuration -}}
{{- if or (lt $sessionDuration 900) (gt $sessionDuration 43200) -}}
{{- fail "console.sessionDuration must be an integer between 900 and 43200 seconds" -}}
{{- end -}}
{{- $maxSessions := int $console.maxSessionsPerParent -}}
{{- if or (lt $maxSessions 1) (gt $maxSessions 1024) -}}
{{- fail "console.maxSessionsPerParent must be an integer between 1 and 1024" -}}
{{- end -}}
{{- if not (kindIs "slice" $console.trustedProxies) -}}
{{- fail "console.trustedProxies must be a list of literal IP addresses or CIDR prefixes" -}}
{{- end -}}
{{- $behindProxy := gt (len $console.trustedProxies) 0 -}}
{{- if and (not $.Values.tls.enabled) (not $behindProxy) -}}
{{- fail "console.trustedProxies and console.publicURL are required for a cleartext non-loopback Console; alternatively enable tls.enabled" -}}
{{- end -}}
{{- if and $console.publicURL (not (regexMatch `^https://(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(:[0-9]{1,5})?/?$` $console.publicURL)) -}}
{{- fail "console.publicURL must use https:// with a bare origin host (no path/query/fragment)" -}}
{{- end -}}
{{- if and $console.s3PublicURL (not (regexMatch `^https://(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(:[0-9]{1,5})?/?$` $console.s3PublicURL)) -}}
{{- fail "console.s3PublicURL must use https:// with a bare origin host (no path/query/fragment)" -}}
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
