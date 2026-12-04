{{/*
Object storage: where every consumer (the request logger, MLflow, backups of
application data) keeps its objects, in one of three modes. Each mode is a
protocol and a location, never a cloud.

  bundled    RustFS in this release (object-storage/), spoken to over S3 at
             http://<fullname>-object-storage:9000, with the keys in the
             Secret objectStorage.bundled.existingSecret (or generated)
  s3         the site's own S3 store: AWS itself when objectStorage.s3.endpoint
             is empty, else the S3-compatible server it names; keys access-key
             and secret-key in objectStorage.s3.existingSecret
  azureBlob  the site's own storage account, by the connection string in
             objectStorage.azureBlob.existingSecret (key connection-string)

Nothing creates a bucket unless a consumer does: each consumer runs
`llmoxie.objectStorage.ensureInit` for the bucket it uses.
*/}}

{{/* `s3` or `azureBlob`: the protocol the consumers speak. */}}
{{- define "llmoxie.objectStorage.protocol" -}}
{{- if eq (toString .Values.objectStorage.mode) "azureBlob" -}}azureBlob{{- else -}}s3{{- end -}}
{{- end }}

{{/* The Secret of the store's credentials, in the mode in use. */}}
{{- define "llmoxie.objectStorage.secret" -}}
{{- $storage := .Values.objectStorage -}}
{{- if eq (toString $storage.mode) "bundled" -}}
{{- include "llmoxie.secret.name" (list . $storage.bundled.existingSecret "object-storage" "objectStorage.bundled") -}}
{{- else if eq (toString $storage.mode) "s3" -}}
{{- include "llmoxie.secret.name" (list . $storage.s3.existingSecret "object-storage-s3" "objectStorage.s3") -}}
{{- else -}}
{{- include "llmoxie.secret.name" (list . $storage.azureBlob.existingSecret "object-storage-azure-blob" "objectStorage.azureBlob") -}}
{{- end -}}
{{- end }}

{{/*
The same settings under the request logger's own names (adl_logger.py), so the
LiteLLM container's standard AWS variables stay free for its model providers
(litellm.envFromSecrets). S3: LLMOXIE_LOG_ACCESS_KEY_ID
LLMOXIE_LOG_SECRET_ACCESS_KEY LLMOXIE_LOG_REGION, and LLMOXIE_LOG_ENDPOINT_URL
only with an endpoint. Azure Blob: AZURE_STORAGE_CONNECTION_STRING, as in
llmoxie.objectStorage.env.
*/}}
{{- define "llmoxie.objectStorage.loggerEnv" -}}
{{- include "llmoxie.objectStorage.envAs" (list . (dict
    "accessKey" "LLMOXIE_LOG_ACCESS_KEY_ID"
    "secretKey" "LLMOXIE_LOG_SECRET_ACCESS_KEY"
    "region" "LLMOXIE_LOG_REGION"
    "endpoint" "LLMOXIE_LOG_ENDPOINT_URL")) | trim -}}
{{- end }}

{{/*
The store's settings under the names given: call with (list $ <names>), where
<names> maps accessKey, secretKey, region and endpoint to variable names; a
part left out of the map is not set. The keys arrive only by secretKeyRef.
Azure Blob ignores the names: AZURE_STORAGE_CONNECTION_STRING. Its output
starts with a newline: pipe it through trim.
*/}}
{{- define "llmoxie.objectStorage.envAs" -}}
{{- $root := index . 0 -}}
{{- $names := index . 1 -}}
{{- $storage := $root.Values.objectStorage -}}
{{- $secret := include "llmoxie.objectStorage.secret" $root -}}
{{- if eq (include "llmoxie.objectStorage.protocol" $root) "azureBlob" -}}
- name: AZURE_STORAGE_CONNECTION_STRING
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: connection-string }
{{- else -}}
{{- $bundled := eq (toString $storage.mode) "bundled" -}}
{{- $endpoint := $storage.s3.endpoint -}}
{{- if $bundled -}}
{{- $endpoint = printf "http://%s-object-storage:9000" (include "llmoxie.fullname" $root) -}}
{{- end -}}
{{- with $names.accessKey }}
- name: {{ . }}
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: access-key }
{{- end }}
{{- with $names.secretKey }}
- name: {{ . }}
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: secret-key }
{{- end }}
{{- with $names.region }}
- name: {{ . }}
  {{- /* RustFS answers to us-east-1 unless told otherwise. */}}
  value: {{ ternary "us-east-1" $storage.s3.region $bundled | quote }}
{{- end }}
{{- if and $endpoint $names.endpoint }}
- name: {{ $names.endpoint }}
  value: {{ $endpoint | quote }}
{{- end }}
{{- end }}
{{- end }}
