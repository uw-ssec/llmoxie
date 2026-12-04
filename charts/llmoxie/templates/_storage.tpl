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
