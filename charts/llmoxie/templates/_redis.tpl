{{/*
Redis: where LiteLLM keeps the rate-limit and budget counters its replicas
share, in one of three modes.

  bundled   Valkey in this release (redis/), at <fullname>-redis:6379, with the
            password in the Secret redis.bundled.existingSecret (or generated).
            It keeps nothing on disk: the counters start again after a restart.
  external  the site's own Redis at redis.external.host and .port, with the
            password in redis.external.existingSecret; TLS with
            redis.external.tls
  disabled  none; LiteLLM keeps its counters in each replica's memory

Both Secrets hold the key redis-password.
*/}}

{{/* The Secret of the password, in the mode in use (bundled or external). */}}
{{- define "llmoxie.redis.secret" -}}
{{- $redis := .Values.redis -}}
{{- if eq (toString $redis.mode) "external" -}}
{{- include "llmoxie.secret.name" (list . $redis.external.existingSecret "redis-external" "redis.external") -}}
{{- else -}}
{{- include "llmoxie.secret.name" (list . $redis.bundled.existingSecret "redis" "redis.bundled") -}}
{{- end -}}
{{- end }}

{{/*
The variables a consumer reads to reach Redis: REDIS_HOST REDIS_PORT
REDIS_PASSWORD, and REDIS_SSL=true with TLS. Nothing with redis.mode disabled.
*/}}
{{- define "llmoxie.redis.env" -}}
{{- $redis := .Values.redis -}}
{{- $mode := toString $redis.mode -}}
{{- if ne $mode "disabled" -}}
{{- $external := eq $mode "external" -}}
- name: REDIS_HOST
  value: {{ ternary $redis.external.host (printf "%s-redis" (include "llmoxie.fullname" .)) $external | quote }}
- name: REDIS_PORT
  value: {{ ternary $redis.external.port 6379 $external | toString | quote }}
- name: REDIS_PASSWORD
  valueFrom:
    secretKeyRef: { name: {{ include "llmoxie.redis.secret" . }}, key: redis-password }
{{- if and $external $redis.external.tls }}
- name: REDIS_SSL
  value: "true"
{{- end }}
{{- end }}
{{- end }}
