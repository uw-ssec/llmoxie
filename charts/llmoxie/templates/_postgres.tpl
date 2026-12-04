{{/*
PostgreSQL: how every service reaches its database, in either mode.

  bundled   a CloudNativePG Cluster this release runs (postgres/cluster.yaml);
            the setup Job logs in as the operator's superuser
  external  the site's own server, from the Secret postgres.external.existingSecret
            (keys host, port, username, password, sslmode, optionally ca.crt)

Each service logs in with its own login, the Secret postgres.logins.<service>
(keys username, password), unless postgres.external.sharedLogin makes every
service use the admin login.
*/}}

{{/* Where the CA bundle of an external server is mounted, with caBundle on. */}}
{{- define "llmoxie.postgres.caDir" -}}/etc/llmoxie/postgres-ca{{- end }}

{{/* True (non-empty) when an external server's CA bundle is mounted. */}}
{{- define "llmoxie.postgres.ca" -}}
{{- if and (eq (toString .Values.postgres.mode) "external") .Values.postgres.external.caBundle -}}true{{- end -}}
{{- end }}

{{/*
The services with a database in this release, as a YAML list; read it with
`fromYamlArray`. Each is a key of postgres.databases and postgres.logins.
*/}}
{{- define "llmoxie.postgres.services" -}}
{{- $services := list "litellm" -}}
{{- if .Values.mlflow.enabled -}}
{{- $services = append $services "mlflow" -}}
{{- end -}}
{{- toYaml $services -}}
{{- end }}

{{/* True (non-empty) when each service has its own login, not the admin's. */}}
{{- define "llmoxie.postgres.ownLogins" -}}
{{- if not (and (eq (toString .Values.postgres.mode) "external") .Values.postgres.external.sharedLogin) -}}true{{- end -}}
{{- end }}

{{/* The Secret of the admin login. */}}
{{- define "llmoxie.postgres.adminSecret" -}}
{{- if eq (toString .Values.postgres.mode) "external" -}}
{{- include "llmoxie.secret.name" (list . .Values.postgres.external.existingSecret "postgres-external" "postgres.external") -}}
{{- else -}}
{{- include "llmoxie.fullname" . }}-postgres-superuser
{{- end -}}
{{- end }}

{{/* The Secret of a service's login. Call with (list $ "<service>"). */}}
{{- define "llmoxie.postgres.loginSecret" -}}
{{- $root := index . 0 -}}
{{- $service := index . 1 -}}
{{- if include "llmoxie.postgres.ownLogins" $root -}}
{{- include "llmoxie.secret.name" (list $root (index $root.Values.postgres.logins $service).existingSecret (printf "db-%s" $service) (printf "postgres.logins.%s" $service)) -}}
{{- else -}}
{{- include "llmoxie.postgres.adminSecret" $root -}}
{{- end -}}
{{- end }}

{{/*
The libpq variables of one login. Call with (list $ "<service>") or
(list $ "admin"): PGHOST PGPORT PGUSER PGPASSWORD PGSSLMODE PGDATABASE, and
PGSSLROOTCERT with a CA bundle. A service's PGDATABASE is
postgres.databases.<service>; the admin's is `postgres`. A container with a CA
bundle also needs `llmoxie.postgres.caVolumeMount`, and its pod
`llmoxie.postgres.caVolume`.
*/}}
{{- define "llmoxie.postgres.env" -}}
{{- $root := index . 0 -}}
{{- $service := index . 1 -}}
{{- $pg := $root.Values.postgres -}}
{{- $login := "" -}}
{{- $database := "postgres" -}}
{{- if eq $service "admin" -}}
{{- $login = include "llmoxie.postgres.adminSecret" $root -}}
{{- else -}}
{{- $login = include "llmoxie.postgres.loginSecret" (list $root $service) -}}
{{- $database = index $pg.databases $service -}}
{{- end -}}
{{- $external := eq (toString $pg.mode) "external" -}}
{{- $server := "" -}}
{{- if $external -}}
{{- $server = include "llmoxie.postgres.adminSecret" $root -}}
{{- end -}}
- name: PGHOST
{{- if $external }}
  valueFrom:
    secretKeyRef: { name: {{ $server }}, key: host }
{{- else }}
  value: {{ include "llmoxie.fullname" $root }}-postgres-rw
{{- end }}
- name: PGPORT
{{- if $external }}
  valueFrom:
    secretKeyRef: { name: {{ $server }}, key: port }
{{- else }}
  value: "5432"
{{- end }}
- name: PGUSER
  valueFrom:
    secretKeyRef: { name: {{ $login }}, key: username }
- name: PGPASSWORD
  valueFrom:
    secretKeyRef: { name: {{ $login }}, key: password }
- name: PGSSLMODE
{{- if $external }}
  valueFrom:
    secretKeyRef: { name: {{ $server }}, key: sslmode }
{{- else }}
  value: require
{{- end }}
- name: PGDATABASE
  value: {{ $database | quote }}
{{- if include "llmoxie.postgres.ca" $root }}
- name: PGSSLROOTCERT
  value: {{ include "llmoxie.postgres.caDir" $root }}/ca.crt
{{- end }}
{{- end }}

{{/*
A service's database URL, for an env value after `llmoxie.postgres.env` of the
same service: Kubernetes expands the $(VAR) references. Login names and
passwords must be URL-safe; the setup Job refuses any that are not. Call with
(list $ "<service>").
*/}}
{{- define "llmoxie.postgres.url" -}}
{{- $root := index . 0 -}}
{{- printf "postgresql://$(PGUSER):$(PGPASSWORD)@$(PGHOST):$(PGPORT)/%s?sslmode=$(PGSSLMODE)" (index $root.Values.postgres.databases (index . 1)) -}}
{{- if include "llmoxie.postgres.ca" $root }}&sslrootcert=$(PGSSLROOTCERT){{ end -}}
{{- end }}

{{/* The pod volume of an external server's CA bundle; empty without one. */}}
{{- define "llmoxie.postgres.caVolume" -}}
{{- if include "llmoxie.postgres.ca" . -}}
- name: postgres-ca
  secret:
    secretName: {{ include "llmoxie.postgres.adminSecret" . }}
    items:
      - { key: ca.crt, path: ca.crt }
{{- end }}
{{- end }}

{{/* The container mount of that CA bundle; empty without one. */}}
{{- define "llmoxie.postgres.caVolumeMount" -}}
{{- if include "llmoxie.postgres.ca" . -}}
- name: postgres-ca
  mountPath: {{ include "llmoxie.postgres.caDir" . }}
  readOnly: true
{{- end }}
{{- end }}

{{/*
An init container that returns once the service's login reaches its database.
Call with (list $ "<service>" <image block>); the image needs Python with
psycopg or psycopg2. The pod needs the volume `scripts` (the <fullname>-scripts
ConfigMap) and `llmoxie.postgres.caVolume`.
*/}}
{{- define "llmoxie.postgres.waitInit" -}}
{{- $root := index . 0 -}}
{{- $image := index . 2 -}}
- name: wait-for-db
  image: {{ include "llmoxie.image" $image }}
  imagePullPolicy: {{ $image.pullPolicy }}
  command: [python, /opt/llmoxie/wait_for_db.py]
  env:
    {{- include "llmoxie.postgres.env" (list $root (index . 1)) | nindent 4 }}
  volumeMounts:
    - name: scripts
      mountPath: /opt/llmoxie
      readOnly: true
    {{- with include "llmoxie.postgres.caVolumeMount" $root }}{{ . | nindent 4 }}{{ end }}
  securityContext:
    {{- include "llmoxie.containerSecurityContext" $root | nindent 4 }}
    readOnlyRootFilesystem: true
  resources:
    requests: { cpu: 10m, memory: 64Mi }
    limits: { cpu: 200m, memory: 256Mi }
{{- end }}
