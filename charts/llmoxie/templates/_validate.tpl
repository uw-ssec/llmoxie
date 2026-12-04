{{/*
Every cross-field check the schema cannot express, each a `fail` that names the
values to change. The schema already rejects unknown keys and modes. Included
once, from validate.yaml.
*/}}
{{- define "llmoxie.validate" -}}
{{- /* Every Secret the chart reads; each fails naming its path when missing. */}}
{{- $_ := include "llmoxie.secret.name" (list $ .Values.litellm.keys.existingSecret "litellm-keys" "litellm.keys") }}
{{- end }}
