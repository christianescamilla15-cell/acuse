# Lo que se instala tal cual: el operador que cuida las bases, Prometheus y Grafana. Versiones fijas; de fábrica se
# apaga todo lo que aquí no se usa.

locals {
  # Prometheus y Grafana viven fuera de los nodos que se van a vaciar y romper: quien cuenta lo que pasó no puede irse
  # junto con ellos.
  aparte = {
    nodeSelector = { "node-role.kubernetes.io/control-plane" = "" }
    tolerations  = [{ key = "node-role.kubernetes.io/control-plane", operator = "Exists", effect = "NoSchedule" }]
  }
}

resource "helm_release" "operador" {
  name       = "cnpg"
  repository = "https://cloudnative-pg.github.io/charts"
  chart      = "cloudnative-pg"
  version    = "0.30.0"
  namespace  = kubernetes_namespace_v1.espacio["operador-bd"].metadata[0].name

  values = [yamlencode({
    resources = { requests = { cpu = "50m", memory = "128Mi" }, limits = { memory = "256Mi" } }
  })]

  depends_on = [kubernetes_network_policy_v1.operador, kubernetes_network_policy_v1.api_kubernetes]
}

resource "helm_release" "prometheus" {
  name       = "prometheus"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "prometheus"
  version    = "31.3.1"
  namespace  = kubernetes_namespace_v1.espacio["observatorio"].metadata[0].name

  values = [yamlencode({
    server = merge(local.aparte, {
      # 5 s y no un minuto: aquí las fallas duran segundos y con la separación habitual no se verían.
      global           = { scrape_interval = "5s", scrape_timeout = "4s", evaluation_interval = "5s" }
      persistentVolume = { enabled = false }
      service          = { type = "NodePort", nodePort = 30090 }
      resources        = { requests = { cpu = "100m", memory = "400Mi" }, limits = { memory = "1Gi" } }
    })
    serverFiles = {
      "alerting_rules.yml" = yamldecode(file("${path.module}/../observabilidad/reglas.yaml"))
    }
    # De lo que el chart sabe descubrir sólo hace falta una cosa: los pods que se anuncian con una anotación.
    scrapeConfigs = {
      for trabajo in [
        "prometheus", "kubernetes-api-servers", "kubernetes-nodes", "kubernetes-nodes-cadvisor",
        "kubernetes-service-endpoints", "kubernetes-service-endpoints-slow", "prometheus-pushgateway",
        "kubernetes-services", "kubernetes-pods-slow",
      ] : trabajo => { enabled = false }
    }
    configmapReload          = { prometheus = { enabled = false } }
    alertmanager             = { enabled = false }
    kube-state-metrics       = { enabled = false }
    prometheus-node-exporter = { enabled = false }
    prometheus-pushgateway   = { enabled = false }
  })]

  depends_on = [kubernetes_network_policy_v1.observar, kubernetes_network_policy_v1.api_kubernetes]
}

resource "kubernetes_config_map_v1" "tablero" {
  metadata {
    name      = "tablero-acuse"
    namespace = kubernetes_namespace_v1.espacio["observatorio"].metadata[0].name
  }
  data = { "acuse.json" = file("${path.module}/../observabilidad/tablero.json") }
}

resource "helm_release" "grafana" {
  name       = "grafana"
  repository = "https://grafana-community.github.io/helm-charts"
  chart      = "grafana"
  version    = "15.1.0"
  namespace  = kubernetes_namespace_v1.espacio["observatorio"].metadata[0].name

  values = [yamlencode(merge(local.aparte, {
    service   = { type = "NodePort", nodePort = 30030 }
    resources = { requests = { cpu = "50m", memory = "192Mi" }, limits = { memory = "768Mi" } }
    # Se mira sin cuenta y no se edita desde la pantalla: el tablero es un archivo de este repositorio.
    "grafana.ini" = {
      "auth.anonymous" = { enabled = true, org_role = "Viewer" }
      auth             = { disable_login_form = true }
      analytics        = { check_for_updates = false, reporting_enabled = false }
    }
    datasources = {
      "datasources.yaml" = {
        apiVersion = 1
        datasources = [{
          name     = "Prometheus", uid = "prometheus", type = "prometheus", access = "proxy", isDefault = true
          url      = "http://prometheus-server.${kubernetes_namespace_v1.espacio["observatorio"].metadata[0].name}.svc"
          jsonData = { timeInterval = "5s" }
        }]
      }
    }
    dashboardProviders = {
      "dashboardproviders.yaml" = {
        apiVersion = 1
        providers = [{
          name    = "acuse", folder = "", type = "file", editable = false, disableDeletion = true
          options = { path = "/var/lib/grafana/dashboards/acuse" }
        }]
      }
    }
    dashboardsConfigMaps         = { acuse = kubernetes_config_map_v1.tablero.metadata[0].name }
    testFramework                = { enabled = false }
    rbac                         = { create = false }
    automountServiceAccountToken = false
  }))]

  depends_on = [kubernetes_network_policy_v1.observar]
}
