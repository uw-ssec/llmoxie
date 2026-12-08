{{/*
Every cross-field check the schema cannot express, each a `fail` that names the
values to change. The schema already rejects unknown keys and modes. Included
once, from validate.yaml.
*/}}
{{- define "llmoxie.validate" -}}
{{- /* Helm drops a key set to null before the schema sees it. */}}
{{- if not (has .Values.postgres.mode (list "bundled" "external")) }}
{{- fail "postgres.mode must be bundled or external" }}
{{- end }}
{{- /* Every Secret the chart reads; each fails naming its path when missing. */}}
{{- range $s := fromYamlArray (include "llmoxie.secrets" .) }}
{{- $_ := include "llmoxie.secret.name" (list $ $s.existingSecret $s.suffix $s.path) }}
{{- if and (not $s.existingSecret) (not $s.keys) }}
{{- fail (printf "Secret for %s is not set: set %s.existingSecret; the chart cannot generate it, because %s" $s.path $s.path $s.reason) }}
{{- end }}
{{- end }}
{{- if and (eq (toString .Values.postgres.mode) "bundled") (not (.Capabilities.APIVersions.Has "postgresql.cnpg.io/v1/Cluster")) }}
{{- fail "postgres.mode=bundled needs the CloudNativePG operator, and the cluster serves no postgresql.cnpg.io/v1 Cluster. Install the operator first, or set postgres.mode=external." }}
{{- end }}
{{- /* Database names go into URLs, which the chart cannot percent-encode. */}}
{{- range $service := fromYamlArray (include "llmoxie.postgres.services" .) }}
{{- $db := index $.Values.postgres.databases $service | default "" }}
{{- if not (regexMatch "^[A-Za-z0-9._~-]+$" $db) }}
{{- fail (printf "postgres.databases.%s must be set and use only A-Z a-z 0-9 . _ ~ -, because it goes into a database URL" $service) }}
{{- end }}
{{- end }}
{{- end }}
