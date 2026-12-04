{{/*
Backups: everything goes to backup.destination, a store configured apart from
application storage and never the bundled one (llmoxie.validate refuses both a
missing destination and the bundled store).

  continuous  bundled PostgreSQL only: the Barman Cloud plugin archives WAL and
              takes scheduled base backups through the ObjectStore
              <fullname>-backup (backup/objectstore.yaml, scheduledbackup.yaml)
  pgDump      a CronJob per database, <fullname>-pgdump-<service>, running
              backup_postgres.py from the backup image (backup/pgdump-cronjob.yaml)
  restore     a Job on request that restores one dump (backup/pgdump-restore-job.yaml)
*/}}

{{/* The plugin's name, as the operator knows it. */}}
{{- define "llmoxie.backup.plugin" -}}barman-cloud.cloudnative-pg.io{{- end }}

{{/* True (non-empty) when the plugin backs up bundled PostgreSQL. */}}
{{- define "llmoxie.backup.continuous" -}}
{{- if and .Values.backup.enabled (eq (toString .Values.postgres.mode) "bundled") -}}true{{- end -}}
{{- end }}

{{/*
True (non-empty) when the pg_dump CronJobs render: backup.pgDump.enabled, or
when that is null, with external PostgreSQL.
*/}}
{{- define "llmoxie.backup.pgDump" -}}
{{- $enabled := .Values.backup.pgDump.enabled -}}
{{- if not (kindIs "bool" $enabled) -}}
{{- $enabled = eq (toString .Values.postgres.mode) "external" -}}
{{- end -}}
{{- if and .Values.backup.enabled $enabled -}}true{{- end -}}
{{- end }}

{{/*
True (non-empty) while a restore of LiteLLM's database is requested. The
migration Job does not render then (litellm/migrations-job.yaml), so the
upgrade that turns the restore off creates it again.
*/}}
{{- define "llmoxie.backup.restoringLitellm" -}}
{{- $restore := .Values.backup.pgDump.restore -}}
{{- if and $restore.enabled (eq (toString $restore.database) "litellm") -}}true{{- end -}}
{{- end }}

{{/* The CloudNativePG Cluster's name, the default archive server name. */}}
{{- define "llmoxie.backup.clusterName" -}}
{{- include "llmoxie.fullname" . }}-postgres
{{- end }}

{{/* The server name this Cluster archives under. */}}
{{- define "llmoxie.backup.serverName" -}}
{{- default (include "llmoxie.backup.clusterName" .) .Values.backup.continuous.serverName -}}
{{- end }}

{{/* The server name a recovery reads from. */}}
{{- define "llmoxie.backup.sourceServerName" -}}
{{- default (include "llmoxie.backup.clusterName" .) .Values.postgres.bundled.recovery.sourceServerName -}}
{{- end }}

{{/*
A point-in-time recovery's identity, for the pod template of a Job that must
run again against the recovered Cluster (the setup and migration Jobs): an
annotations block naming its source and target, which feeds the Job's name
hash. Empty without a recovery of bundled PostgreSQL, so those pods, and so
their names, are what they were before recovery existed.
*/}}
{{- define "llmoxie.backup.recoveryAnnotations" -}}
{{- $recovery := .Values.postgres.bundled.recovery -}}
{{- if and $recovery.enabled (eq (toString .Values.postgres.mode) "bundled") -}}
annotations:
  llmoxie/recovery: {{ printf "%s@%s" (include "llmoxie.backup.sourceServerName" .) (default "end" $recovery.targetTime) | quote }}
{{- end -}}
{{- end }}

{{/* The Secret of the destination's credentials. */}}
{{- define "llmoxie.backup.secret" -}}
{{- include "llmoxie.secret.name" (list . .Values.backup.destination.existingSecret "backup-destination" "backup.destination") -}}
{{- end }}

{{/* True (non-empty) when the destination is Azure Blob; else it is S3. */}}
{{- define "llmoxie.backup.azure" -}}
{{- if eq (toString .Values.backup.destination.protocol) "azureBlob" -}}true{{- end -}}
{{- end }}

{{/*
The destination as the backup scripts name it (fsspec): s3://<bucket>/ or
az://<container>/. Each dump goes under <database>/.
*/}}
{{- define "llmoxie.backup.destinationUrl" -}}
{{- $dest := .Values.backup.destination -}}
{{- if include "llmoxie.backup.azure" . -}}
{{- printf "az://%s/" $dest.azureBlob.container -}}
{{- else -}}
{{- printf "s3://%s/" $dest.s3.bucket -}}
{{- end -}}
{{- end }}

{{/*
The variables the backup scripts read to reach the destination, in the shape
of llmoxie.objectStorage.env. S3: AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
AWS_DEFAULT_REGION, and with an endpoint AWS_ENDPOINT_URL and the checksum
settings the continuous-backup sidecar has (backup/objectstore.yaml). Azure
Blob: AZURE_STORAGE_CONNECTION_STRING. Then BACKUP_DESTINATION.
*/}}
{{- define "llmoxie.backup.env" -}}
{{- $dest := .Values.backup.destination -}}
{{- $secret := include "llmoxie.backup.secret" . -}}
{{- if include "llmoxie.backup.azure" . -}}
- name: AZURE_STORAGE_CONNECTION_STRING
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: connection-string }
{{- else -}}
- name: AWS_ACCESS_KEY_ID
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: access-key }
- name: AWS_SECRET_ACCESS_KEY
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: secret-key }
- name: AWS_DEFAULT_REGION
  value: {{ $dest.s3.region | quote }}
{{- with $dest.s3.endpoint }}
- name: AWS_ENDPOINT_URL
  value: {{ . | quote }}
# Newer AWS SDKs send checksums that S3-compatible servers may reject.
- name: AWS_REQUEST_CHECKSUM_CALCULATION
  value: when_required
- name: AWS_RESPONSE_CHECKSUM_VALIDATION
  value: when_required
{{- end }}
{{- end }}
- name: BACKUP_DESTINATION
  value: {{ include "llmoxie.backup.destinationUrl" . | quote }}
{{- end }}

{{/*
The pod of a pg_dump or restore Job, in the backup image, logged in as the
service whose database it reads or writes. Call with
(dict "root" $ "service" "<service>" "component" "<component>"
"script" "<file in /app>" "env" <extra env YAML> "tmp" <the /tmp emptyDir>).
*/}}
{{- define "llmoxie.backup.pod" -}}
{{- $root := .root -}}
{{- $image := $root.Values.backup.image -}}
metadata:
  # No chart version here: a Job's pod template is immutable, so a chart
  # upgrade alone must not change it.
  labels:
    {{- include "llmoxie.selectorLabels" (list $root .component) | nindent 4 }}
    app.kubernetes.io/part-of: llmoxie
spec:
  restartPolicy: Never
  enableServiceLinks: false
  automountServiceAccountToken: false
  # The backup image's own user.
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    runAsGroup: 10001
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: {{ .component }}
      image: {{ include "llmoxie.image" $image }}
      imagePullPolicy: {{ $image.pullPolicy }}
      command: [python, /app/{{ .script }}]
      env:
        {{- include "llmoxie.postgres.env" (list $root .service) | nindent 8 }}
        - name: DATABASE_URL
          value: {{ include "llmoxie.postgres.url" (list $root .service) | quote }}
        - name: HOME
          value: /tmp
        - name: TMPDIR
          value: /tmp
        {{- with .env }}{{ . | nindent 8 }}{{ end }}
        {{- include "llmoxie.backup.env" $root | nindent 8 }}
      volumeMounts:
        - name: tmp
          mountPath: /tmp
        {{- with include "llmoxie.postgres.caVolumeMount" $root }}{{ . | nindent 8 }}{{ end }}
      securityContext:
        {{- include "llmoxie.containerSecurityContext" $root | nindent 8 }}
        readOnlyRootFilesystem: true
      resources:
        requests: { cpu: 100m, memory: 128Mi }
        limits: { cpu: "1", memory: 1Gi }
  volumes:
    - name: tmp
      emptyDir: {{ .tmp | toJson }}
    {{- with include "llmoxie.postgres.caVolume" $root }}{{ . | nindent 4 }}{{ end }}
{{- end }}
