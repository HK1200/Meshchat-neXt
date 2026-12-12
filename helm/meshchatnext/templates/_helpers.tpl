{{/*
Expand the name of the chart.
*/}}
{{- define "meshchatnext.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "meshchatnext.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "meshchatnext.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "meshchatnext.labels" -}}
helm.sh/chart: {{ include "meshchatnext.chart" . }}
{{ include "meshchatnext.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "meshchatnext.selectorLabels" -}}
app.kubernetes.io/name: {{ include "meshchatnext.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "meshchatnext.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "meshchatnext.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
PVC name
*/}}
{{- define "meshchatnext.pvcName" -}}
{{- if .Values.persistence.existingClaim }}
{{- .Values.persistence.existingClaim }}
{{- else }}
{{- include "meshchatnext.fullname" . }}-config
{{- end }}
{{- end }}

{{/*
Reject published deployments that omit either authentication bootstrap or an
explicit workload allowlist. These checks intentionally fail chart rendering
instead of creating a reachable first-user setup endpoint.
*/}}
{{- define "meshchatnext.validateExposure" -}}
{{- if hasKey .Values.env "MESHCHAT_AUTH_PASSWORD" }}
{{- fail "env.MESHCHAT_AUTH_PASSWORD is not allowed; use auth.existingSecret" }}
{{- end }}
{{- if hasKey .Values.env "MESHCHAT_AUTH_BYPASS" }}
{{- fail "env.MESHCHAT_AUTH_BYPASS is not allowed by this chart" }}
{{- end }}
{{- if hasKey .Values.env "MESHCHAT_RESET_PASSWORD" }}
{{- fail "env.MESHCHAT_RESET_PASSWORD is not allowed by this chart" }}
{{- end }}
{{- if and .Values.auth.existingSecret (hasKey .Values.env "MESHCHAT_AUTH") }}
{{- fail "env.MESHCHAT_AUTH conflicts with chart-managed authentication" }}
{{- end }}
{{- if .Values.service.enabled }}
{{- $_ := required "auth.existingSecret is required when service.enabled is true" .Values.auth.existingSecret }}
{{- $_ := required "auth.passwordKey is required when service.enabled is true" .Values.auth.passwordKey }}
{{- if and .Values.networkPolicy.enabled (empty .Values.networkPolicy.ingressFrom) }}
{{- fail "networkPolicy.ingressFrom must identify intended clients when service.enabled is true" }}
{{- end }}
{{- end }}
{{- if and .Values.ingress.enabled (not .Values.service.enabled) }}
{{- fail "service.enabled must be true when ingress.enabled is true" }}
{{- end }}
{{- end }}
