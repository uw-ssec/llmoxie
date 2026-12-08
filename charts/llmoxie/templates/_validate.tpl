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
{{- if not (has .Values.objectStorage.mode (list "bundled" "s3" "azureBlob")) }}
{{- fail "objectStorage.mode must be bundled, s3 or azureBlob" }}
{{- end }}
{{- if not (has .Values.redis.mode (list "bundled" "external" "disabled")) }}
{{- fail "redis.mode must be bundled, external or disabled" }}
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
{{- /* Consumers compose wasbs://<container>@<account>.blob.<suffix>/ from it. */}}
{{- if and (eq (toString .Values.objectStorage.mode) "azureBlob") (not .Values.objectStorage.azureBlob.accountName) }}
{{- fail "objectStorage.mode=azureBlob needs objectStorage.azureBlob.accountName, the storage account the connection string names" }}
{{- end }}
{{- if and (eq (toString .Values.redis.mode) "external") (not .Values.redis.external.host) }}
{{- fail "redis.mode=external needs redis.external.host, the site's Redis server" }}
{{- end }}
{{- /* Without Redis each replica keeps its own rate-limit and budget counters. */}}
{{- if and (eq (toString .Values.redis.mode) "disabled") (gt (int .Values.litellm.replicas) 1) }}
{{- fail (printf "litellm.replicas is %v, and more than one LiteLLM replica needs Redis to share rate limits and budgets: set redis.mode to bundled or external, or litellm.replicas to 1" .Values.litellm.replicas) }}
{{- end }}
{{- /* Database names go into URLs, which the chart cannot percent-encode. */}}
{{- range $service := fromYamlArray (include "llmoxie.postgres.services" .) }}
{{- $db := index $.Values.postgres.databases $service | default "" }}
{{- if not (regexMatch "^[A-Za-z0-9._~-]+$" $db) }}
{{- fail (printf "postgres.databases.%s must be set and use only A-Z a-z 0-9 . _ ~ -, because it goes into a database URL" $service) }}
{{- end }}
{{- end }}
{{- end }}
