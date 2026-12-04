{{/*
The name of the Secret that holds one piece's credentials. Call with
(list $ <existingSecret> "<suffix>" "<values path>"): the existing Secret when
one is named, else `<fullname>-<suffix>` when secrets.generate is on (secrets.yaml
renders it), else the render fails naming the path. secrets.generate is offered
only for a Secret the chart can generate; llmoxie.validate refuses the others.
*/}}
{{- define "llmoxie.secret.name" -}}
{{- $root := index . 0 -}}
{{- $existing := index . 1 -}}
{{- $suffix := index . 2 -}}
{{- $path := index . 3 -}}
{{- if $existing -}}
{{- $existing -}}
{{- else if $root.Values.secrets.generate -}}
{{- printf "%s-%s" (include "llmoxie.fullname" $root) $suffix -}}
{{- else -}}
{{- range $s := fromYamlArray (include "llmoxie.secrets" $root) -}}
{{- if and (eq $s.path $path) (not $s.keys) -}}
{{- fail (printf "Secret for %s is not set: set %s.existingSecret; the chart cannot generate it, because %s" $path $path $s.reason) -}}
{{- end -}}
{{- end -}}
{{- fail (printf "Secret for %s is not set: set %s.existingSecret, or secrets.generate=true (local and CI only)" $path $path) -}}
{{- end -}}
{{- end }}

{{/*
Every Secret the chart reads that a value names, as a YAML list; read it with
`fromYamlArray`. Each entry is one description that drives both the check in
`llmoxie.validate` and the Secret secrets.yaml renders under secrets.generate:

  path            the values path, whose `existingSecret` names the Secret
  existingSecret  that value
  suffix          the generated Secret is `<fullname>-<suffix>`
  component       its app.kubernetes.io/component label
  keys            each { name, prefix, length }: <prefix> plus <length> random
                  alphanumerics (length 0: the prefix alone). Empty: the chart
                  can never generate it, and `reason` says why.

To add a Secret, append an entry here; its consumers call `llmoxie.secret.name`
with the same existingSecret, suffix and path.
*/}}
{{- define "llmoxie.secrets" -}}
{{- $secrets := list -}}
{{- $keys := .Values.litellm.keys -}}
{{- $litellmKeys := list (dict "name" "master-key" "prefix" "sk-" "length" 48) -}}
{{- if not $keys.noSaltKey -}}
{{- $litellmKeys = append $litellmKeys (dict "name" "salt-key" "prefix" "" "length" 48) -}}
{{- end -}}
{{- $secrets = append $secrets (dict "path" "litellm.keys" "existingSecret" $keys.existingSecret "suffix" "litellm-keys" "component" "litellm" "keys" $litellmKeys) -}}
{{- if eq (toString .Values.postgres.mode) "external" -}}
{{- $secrets = append $secrets (dict "path" "postgres.external" "existingSecret" .Values.postgres.external.existingSecret "suffix" "postgres-external" "component" "postgres" "keys" (list) "reason" "it holds the credentials of the site's own server") -}}
{{- end -}}
{{- if include "llmoxie.postgres.ownLogins" . -}}
{{- range $service := fromYamlArray (include "llmoxie.postgres.services" .) -}}
{{- $login := list (dict "name" "username" "prefix" $service "length" 0) (dict "name" "password" "prefix" "" "length" 32) -}}
{{- if not $.Values.postgres.setupJob.enabled -}}
{{- $login = (list) -}}
{{- end -}}
{{- $secrets = append $secrets (dict "path" (printf "postgres.logins.%s" $service) "existingSecret" (index $.Values.postgres.logins $service).existingSecret "suffix" (printf "db-%s" $service) "component" "postgres" "keys" $login "reason" "postgres.setupJob.enabled is false, so the login must already exist on the server") -}}
{{- end -}}
{{- end -}}
{{- $redis := .Values.redis -}}
{{- if eq (toString $redis.mode) "bundled" -}}
{{- $secrets = append $secrets (dict "path" "redis.bundled" "existingSecret" $redis.bundled.existingSecret "suffix" "redis" "component" "redis" "keys" (list (dict "name" "redis-password" "prefix" "" "length" 32))) -}}
{{- else if eq (toString $redis.mode) "external" -}}
{{- $secrets = append $secrets (dict "path" "redis.external" "existingSecret" $redis.external.existingSecret "suffix" "redis-external" "component" "redis" "keys" (list) "reason" "it holds the password of the site's own Redis") -}}
{{- end -}}
{{- $storage := .Values.objectStorage -}}
{{- if eq (toString $storage.mode) "bundled" -}}
{{- $storeKeys := list (dict "name" "access-key" "prefix" "llmoxie" "length" 12) (dict "name" "secret-key" "prefix" "" "length" 40) -}}
{{- $secrets = append $secrets (dict "path" "objectStorage.bundled" "existingSecret" $storage.bundled.existingSecret "suffix" "object-storage" "component" "object-storage" "keys" $storeKeys) -}}
{{- else if eq (toString $storage.mode) "s3" -}}
{{- $secrets = append $secrets (dict "path" "objectStorage.s3" "existingSecret" $storage.s3.existingSecret "suffix" "object-storage-s3" "component" "object-storage" "keys" (list) "reason" "it holds the keys of the site's own store") -}}
{{- else if eq (toString $storage.mode) "azureBlob" -}}
{{- $secrets = append $secrets (dict "path" "objectStorage.azureBlob" "existingSecret" $storage.azureBlob.existingSecret "suffix" "object-storage-azure-blob" "component" "object-storage" "keys" (list) "reason" "it holds the connection string of the site's own storage account") -}}
{{- end -}}
{{- if .Values.backup.enabled -}}
{{- $secrets = append $secrets (dict "path" "backup.destination" "existingSecret" .Values.backup.destination.existingSecret "suffix" "backup-destination" "component" "backup" "keys" (list) "reason" "it holds the credentials of the backup store, which lives outside this release; set backup.destination to that store, or backup.enabled=false to back up nothing") -}}
{{- end -}}
{{- toYaml $secrets -}}
{{- end }}

{{/*
True (non-empty) when the chart renders the Secret itself: none is named and
secrets.generate is on. Call with (list $ <existingSecret>).
*/}}
{{- define "llmoxie.secret.generated" -}}
{{- $root := index . 0 -}}
{{- if and (not (index . 1)) $root.Values.secrets.generate -}}true{{- end -}}
{{- end }}

{{/*
A generated value, base64-encoded for a Secret's `data`. Call with
(list $ "<secret name>" "<key>" "<prefix>" <length>): the value the Secret in the
cluster already holds, so an upgrade keeps it, else <prefix> plus <length>
random alphanumerics. Only the generation path uses `lookup`; `helm template`
sees no cluster and always generates, so a renderer without cluster access
(helm template piped to kubectl apply, Argo CD) makes new keys on every render,
the LiteLLM salt key included: secrets.generate must be off there.
*/}}
{{- define "llmoxie.secret.value" -}}
{{- $root := index . 0 -}}
{{- $key := index . 2 -}}
{{- $current := lookup "v1" "Secret" $root.Release.Namespace (index . 1) -}}
{{- $data := dig "data" dict $current -}}
{{- if hasKey $data $key -}}
{{- index $data $key -}}
{{- else -}}
{{- printf "%s%s" (index . 3) (randAlphaNum (index . 4)) | b64enc -}}
{{- end -}}
{{- end }}
