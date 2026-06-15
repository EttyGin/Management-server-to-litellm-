{{- define "key-manager.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "key-manager.fullname" -}}
{{- printf "%s-%s" .Release.Name (include "key-manager.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "key-manager.labels" -}}
app.kubernetes.io/name: {{ include "key-manager.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "key-manager.selectorLabels" -}}
app.kubernetes.io/name: {{ include "key-manager.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "key-manager.secretName" -}}
{{- if .Values.masterKey.existingSecret -}}
{{- .Values.masterKey.existingSecret -}}
{{- else -}}
{{- printf "%s-master-key" (include "key-manager.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "key-manager.secretKey" -}}
{{- .Values.masterKey.existingSecretKey | default "LITELLM_MASTER_KEY" -}}
{{- end -}}
