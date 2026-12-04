{{/*
The name of the Secret that holds one piece's credentials. Call with
(list $ <existingSecret> "<suffix>" "<values path>"): the existing Secret when
one is named, else `<fullname>-<suffix>` when secrets.generate is on (secrets.yaml
renders it), else the render fails naming the path.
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
{{- fail (printf "Secret for %s is not set: set %s.existingSecret, or secrets.generate=true (local and CI only)" $path $path) -}}
{{- end -}}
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
sees no cluster and always generates.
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
