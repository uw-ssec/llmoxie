{{/*
The prefix of every object name: fullnameOverride if set, else the release
name. Truncated to 35 characters so the longest name built on it, the
migration Job `<fullname>-litellm-migrations-<8 hex>`, stays within
Kubernetes' 63.
*/}}
{{- define "llmoxie.fullname" -}}
{{- default .Release.Name .Values.fullnameOverride | trunc 35 | trimSuffix "-" }}
{{- end }}

{{/* Labels for every object. Call with (list $ "<component>"). */}}
{{- define "llmoxie.labels" -}}
{{- $root := index . 0 -}}
helm.sh/chart: {{ printf "%s-%s" $root.Chart.Name $root.Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/managed-by: {{ $root.Release.Service }}
app.kubernetes.io/part-of: llmoxie
{{ include "llmoxie.selectorLabels" . }}
{{- end }}

{{/*
Labels for a pod template. Call with (list $ "<component>"). No chart version:
a chart release alone must not restart every pod, nor rename and re-run a Job
whose name hashes its pod.
*/}}
{{- define "llmoxie.podLabels" -}}
{{ include "llmoxie.selectorLabels" . }}
app.kubernetes.io/part-of: llmoxie
{{- end }}

{{/* Labels a selector matches on. Call with (list $ "<component>"). */}}
{{- define "llmoxie.selectorLabels" -}}
{{- $root := index . 0 -}}
app.kubernetes.io/name: {{ default $root.Chart.Name $root.Values.nameOverride | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/instance: {{ $root.Release.Name }}
app.kubernetes.io/component: {{ index . 1 }}
{{- end }}

{{/* `repository:tag@digest` from an image block; no `@digest` when it is empty. */}}
{{- define "llmoxie.image" -}}
{{- printf "%s:%s" .repository .tag }}
{{- with .digest }}@{{ . }}{{ end }}
{{- end }}

{{/* The security context every container uses. */}}
{{- define "llmoxie.containerSecurityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop:
    - ALL
runAsNonRoot: true
seccompProfile:
  type: RuntimeDefault
{{- end }}

{{/*
A Job name that changes when the Job's spec does, so an upgrade runs a new Job
instead of patching an immutable one. Call with (list $ "<base>" <spec string>);
yields <fullname>-<base>-<first 8 hex of the spec's sha256>.
*/}}
{{- define "llmoxie.jobName" -}}
{{- $root := index . 0 -}}
{{- printf "%s-%s-%s" (include "llmoxie.fullname" $root) (index . 1) (index . 2 | sha256sum | trunc 8) }}
{{- end }}
