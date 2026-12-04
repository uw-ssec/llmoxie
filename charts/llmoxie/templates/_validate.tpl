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
{{- include "llmoxie.validate.backup" . }}
{{- end }}

{{/*
Backups go to a destination outside the release, never to the bundled store,
and a recovered Cluster never archives into the archive it recovers from.
*/}}
{{- define "llmoxie.validate.backup" -}}
{{- $backup := .Values.backup }}
{{- $dest := $backup.destination }}
{{- if $backup.enabled }}
{{- if not (has (toString $dest.protocol) (list "s3" "azureBlob")) }}
{{- fail "backup.enabled is true, so backup.destination must name a store outside this release: set backup.destination.protocol to s3 or azureBlob, with its location, or set backup.enabled=false to back up nothing" }}
{{- end }}
{{- if eq (toString $dest.protocol) "s3" }}
{{- if not $dest.s3.bucket }}
{{- fail "backup.destination.protocol=s3 needs backup.destination.s3.bucket" }}
{{- end }}
{{- /* The bundled store, by any name its Service answers to in the cluster. */}}
{{- with $dest.s3.endpoint }}
{{- $endpoint := lower . }}
{{- if not (contains "://" $endpoint) }}
{{- $endpoint = printf "http://%s" $endpoint }}
{{- end }}
{{- $host := regexReplaceAll ":[0-9]*$" (urlParse $endpoint).host "" | trimSuffix "." }}
{{- $store := regexQuoteMeta (printf "%s-object-storage" (include "llmoxie.fullname" $)) }}
{{- $ns := regexQuoteMeta $.Release.Namespace }}
{{- if regexMatch (printf "^(%s-[0-9]+\\.)?%s(-[0-9]+)?(\\.%s(\\.svc(\\..*)?)?)?$" $store $store $ns) $host }}
{{- fail (printf "backup.destination.s3.endpoint %s is this release's bundled object store, and backups must live outside the cluster they protect: point backup.destination at a store elsewhere" $dest.s3.endpoint) }}
{{- end }}
{{- end }}
{{- else }}
{{- if not $dest.azureBlob.container }}
{{- fail "backup.destination.protocol=azureBlob needs backup.destination.azureBlob.container" }}
{{- end }}
{{- if not $dest.azureBlob.accountName }}
{{- fail "backup.destination.protocol=azureBlob needs backup.destination.azureBlob.accountName, the storage account the connection string names" }}
{{- end }}
{{- end }}
{{- if and (include "llmoxie.backup.continuous" .) (not (.Capabilities.APIVersions.Has "barmancloud.cnpg.io/v1/ObjectStore")) }}
{{- fail "backup.enabled with postgres.mode=bundled needs the Barman Cloud plugin of CloudNativePG, and the cluster serves no barmancloud.cnpg.io/v1 ObjectStore. Install the plugin first, or set backup.enabled=false." }}
{{- end }}
{{- end }}
{{- $restore := $backup.pgDump.restore }}
{{- if $restore.enabled }}
{{- $services := fromYamlArray (include "llmoxie.postgres.services" .) }}
{{- if not $backup.enabled }}
{{- fail "backup.pgDump.restore.enabled needs backup.enabled=true: the restore reads its dump from backup.destination" }}
{{- end }}
{{- if not $restore.dumpKey }}
{{- fail "backup.pgDump.restore.enabled needs backup.pgDump.restore.dumpKey, the dump to restore relative to backup.destination, such as litellm_db/2026-12-03T02-00-00Z.dump" }}
{{- end }}
{{- if not (has $restore.database $services) }}
{{- fail (printf "backup.pgDump.restore.database is %q, which is not a database of this release; use one of: %s" (toString $restore.database) (join ", " $services)) }}
{{- end }}
{{- /* A restore replaces the whole database: refuse a dump of another one, as restore_postgres.py also does. */}}
{{- $dbName := toString (index .Values.postgres.databases (toString $restore.database)) }}
{{- $dumpKey := regexReplaceAll "^/+" (toString $restore.dumpKey) "" }}
{{- if not (hasPrefix (printf "%s/" $dbName) $dumpKey) }}
{{- fail (printf "backup.pgDump.restore.dumpKey is %q, which is not under %q, so it is not a dump of %s, the database a restore of %s would replace. To restore a dump of another database, copy it under %s/ first" (toString $restore.dumpKey) (printf "%s/" $dbName) $dbName (toString $restore.database) $dbName) }}
{{- end }}
{{- /* A restore under serving replicas, with no migration Job to follow it. */}}
{{- if and (include "llmoxie.backup.restoringLitellm" .) (gt (int .Values.litellm.replicas) 0) }}
{{- fail (printf "backup.pgDump.restore.database is litellm and litellm.replicas is %v: stop LiteLLM while its database is restored. Set litellm.replicas=0 with the restore; then, once the restore Job has run, turn backup.pgDump.restore.enabled off and set litellm.replicas back in a second upgrade, which migrates the restored database before LiteLLM starts on it" .Values.litellm.replicas) }}
{{- end }}
{{- if and (eq (toString $restore.database) "mlflow") (gt (int .Values.mlflow.replicas) 0) }}
{{- fail (printf "backup.pgDump.restore.database is mlflow and mlflow.replicas is %v: stop MLflow while its database is restored. Set mlflow.replicas=0 with the restore; then, once the restore Job has run, turn backup.pgDump.restore.enabled off and set mlflow.replicas back to 1 in a second upgrade" .Values.mlflow.replicas) }}
{{- end }}
{{- end }}
{{- $recovery := .Values.postgres.bundled.recovery }}
{{- if and $recovery.enabled (eq (toString .Values.postgres.mode) "bundled") }}
{{- if not $backup.enabled }}
{{- fail "postgres.bundled.recovery reads the archive at backup.destination, so it needs backup.enabled=true and that destination" }}
{{- end }}
{{- $source := include "llmoxie.backup.sourceServerName" . }}
{{- if eq (include "llmoxie.backup.serverName" .) $source }}
{{- fail (printf "postgres.bundled.recovery reads the archive %s (postgres.bundled.recovery.sourceServerName; empty means the Cluster's name), and backup.continuous.serverName (empty means the Cluster's name) would archive the recovered Cluster into that same archive and overwrite what it recovers from: set backup.continuous.serverName to a new name, such as %s-r1" $source $source) }}
{{- end }}
{{- end }}
{{- end }}
