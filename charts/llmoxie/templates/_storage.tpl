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
The variables a consumer's SDK reads to reach the store. S3:
AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION, and
AWS_ENDPOINT_URL only with an endpoint (the bundled store always has one; AWS
itself has none). Azure Blob: AZURE_STORAGE_CONNECTION_STRING.
*/}}
{{- define "llmoxie.objectStorage.env" -}}
{{- $storage := .Values.objectStorage -}}
{{- $secret := include "llmoxie.objectStorage.secret" . -}}
{{- if eq (include "llmoxie.objectStorage.protocol" .) "azureBlob" -}}
- name: AZURE_STORAGE_CONNECTION_STRING
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: connection-string }
{{- else -}}
{{- $bundled := eq (toString $storage.mode) "bundled" -}}
{{- $endpoint := $storage.s3.endpoint -}}
{{- if $bundled -}}
{{- $endpoint = printf "http://%s-object-storage:9000" (include "llmoxie.fullname" .) -}}
{{- end -}}
- name: AWS_ACCESS_KEY_ID
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: access-key }
- name: AWS_SECRET_ACCESS_KEY
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: secret-key }
- name: AWS_DEFAULT_REGION
  {{- /* RustFS answers to us-east-1 unless told otherwise. */}}
  value: {{ ternary "us-east-1" $storage.s3.region $bundled | quote }}
{{- with $endpoint }}
- name: AWS_ENDPOINT_URL
  value: {{ . | quote }}
{{- end }}
{{- end }}
{{- end }}

{{/*
An init container that creates a bucket (an Azure Blob container) if it is
missing, and leaves an existing one alone. Call with
(list $ "<bucket>" <image block>), where <bucket> is the bucket's name, such as
.Values.objectStorage.buckets.mlflow; it runs files/ensure_bucket.py in the
consumer's own image, which needs Python with boto3 (S3) or
azure-storage-blob (Azure Blob). The pod needs the volume `scripts` (the
<fullname>-scripts ConfigMap).
*/}}
{{- define "llmoxie.objectStorage.ensureInit" -}}
{{- $root := index . 0 -}}
{{- $image := index . 2 -}}
- name: ensure-bucket
  image: {{ include "llmoxie.image" $image }}
  imagePullPolicy: {{ $image.pullPolicy }}
  command: [python, /opt/llmoxie/ensure_bucket.py]
  env:
    - name: STORAGE_PROTOCOL
      value: {{ include "llmoxie.objectStorage.protocol" $root }}
    - name: BUCKET
      value: {{ index . 1 | quote }}
    {{- include "llmoxie.objectStorage.env" $root | nindent 4 }}
  volumeMounts:
    - name: scripts
      mountPath: /opt/llmoxie
      readOnly: true
  securityContext:
    {{- include "llmoxie.containerSecurityContext" $root | nindent 4 }}
    readOnlyRootFilesystem: true
  resources:
    requests: { cpu: 10m, memory: 64Mi }
    limits: { cpu: 200m, memory: 256Mi }
{{- end }}
