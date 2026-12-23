{{- define "acuse.imagen" -}}
{{ .Values.imagen.repositorio }}:{{ .Values.imagen.etiqueta }}
{{- end }}

{{- define "acuse.etiquetas" -}}
app.kubernetes.io/name: acuse
app.kubernetes.io/version: {{ .Values.imagen.etiqueta | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/* Nadie es root, nadie puede serlo, y nadie escribe en su propio disco. */}}
{{- define "acuse.seguridadPod" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
seccompProfile: {type: RuntimeDefault}
{{- end }}

{{- define "acuse.seguridadContenedor" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: {drop: [ALL]}
{{- end }}

{{- define "acuse.entorno" -}}
- name: ACUSE_BD
  valueFrom: {secretKeyRef: {name: {{ .Values.baseDatos.secreto }}, key: {{ .Values.baseDatos.llave }}}}
- {name: ACUSE_RUTAS, value: /config/rutas.json}
{{- end }}

{{/* Si cambian las rutas o la llave, cambian estas anotaciones y los pods se renuevan solos. */}}
{{- define "acuse.anotaciones" -}}
prometheus.io/scrape: "true"
prometheus.io/port: "8000"
prometheus.io/path: /metrics
acuse/huella-rutas: {{ toJson .Values.rutas | sha256sum | trunc 16 | quote }}
acuse/revision-llave: {{ .Values.llaveAcuses.revision | quote }}
{{- end }}
