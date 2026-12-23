# Dónde vive cada cosa y quién puede hablar con quién. Cada banco es ajeno: su propio espacio y su propia base.

locals {
  espacios = merge(
    {
      acuse        = { cpu = "4", memoria = "5Gi", pods = 25 }
      operador-bd  = { cpu = "1", memoria = "1Gi", pods = 4 }
      observatorio = { cpu = "2", memoria = "3Gi", pods = 8 }
    },
    { for banco in keys(var.bancos) : banco => { cpu = "2", memoria = "2Gi", pods = 8 } },
  )
  con_base = toset(concat(["acuse"], keys(var.bancos)))

  # La API de Kubernetes vista desde un pod: la dirección del servicio y las reales detrás de ella.
  api_kubernetes = {
    puertos = [443, 6443]
    direcciones = concat(
      [data.kubernetes_resource.servicio_api.object.spec.clusterIP],
      flatten([for punto in data.kubernetes_resource.puntos_api.object.endpoints : punto.addresses]),
    )
  }
}

# Se le preguntan al clúster. La alternativa fácil es abrir el 443 a cualquier destino, y con eso quien se metiera a una
# base podría sacar lo que hay en ella a donde quisiera.
data "kubernetes_resource" "servicio_api" {
  api_version = "v1"
  kind        = "Service"
  metadata {
    name      = "kubernetes"
    namespace = "default"
  }
}

data "kubernetes_resource" "puntos_api" {
  api_version = "discovery.k8s.io/v1"
  kind        = "EndpointSlice"
  metadata {
    name      = "kubernetes"
    namespace = "default"
  }
}

resource "kubernetes_namespace_v1" "espacio" {
  for_each = local.espacios

  metadata {
    name = each.key
    labels = {
      # «restricted» lo hace valer Kubernetes, no la buena voluntad del chart: un pod que pida ser root no se crea.
      "pod-security.kubernetes.io/enforce" = "restricted"
      "pod-security.kubernetes.io/warn"    = "restricted"
    }
  }
}

resource "kubernetes_resource_quota_v1" "tope" {
  for_each = local.espacios

  metadata {
    name      = "tope"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    hard = {
      "requests.cpu"    = each.value.cpu
      "requests.memory" = each.value.memoria
      pods              = each.value.pods
    }
  }
}

# Lo que no declare sus recursos recibe éstos; sin ellos, la cuota de arriba lo rechazaría.
resource "kubernetes_limit_range_v1" "omision" {
  for_each = local.espacios

  metadata {
    name      = "omision"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    limit {
      type            = "Container"
      default_request = { cpu = "20m", memory = "64Mi" }
      default         = { memory = "256Mi" }
    }
  }
}

# ------------------------------------------------------------------------------------------- red: nada, salvo lo dicho

resource "kubernetes_network_policy_v1" "nada" {
  for_each = local.espacios

  metadata {
    name      = "nada-salvo-lo-dicho"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector {}
    policy_types = ["Ingress", "Egress"]
  }
}

resource "kubernetes_network_policy_v1" "nombres" {
  for_each = local.espacios

  metadata {
    name      = "resolver-nombres"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector {}
    policy_types = ["Egress"]
    egress {
      to {
        namespace_selector {
          match_labels = { "kubernetes.io/metadata.name" = "kube-system" }
        }
      }
      dynamic "ports" {
        for_each = ["UDP", "TCP"]
        content {
          port     = "53"
          protocol = ports.value
        }
      }
    }
  }
}

# El operador y las bases hablan con la API de Kubernetes: así se elige y se publica la primaria.
resource "kubernetes_network_policy_v1" "api_kubernetes" {
  for_each = merge(
    { operador-bd = {}, observatorio = { "app.kubernetes.io/name" = "prometheus" } },
    { for espacio in local.con_base : espacio => { "cnpg.io/podRole" = "instance" } },
  )

  metadata {
    name      = "hablar-con-kubernetes"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector { match_labels = each.value }
    policy_types = ["Egress"]
    egress {
      dynamic "to" {
        for_each = local.api_kubernetes.direcciones
        content {
          ip_block { cidr = "${to.value}/32" }
        }
      }
      dynamic "ports" {
        for_each = local.api_kubernetes.puertos
        content { port = ports.value }
      }
    }
  }
}

# La primera vez, el operador crea cada base con un trabajo que también habla con la API de Kubernetes.
resource "kubernetes_network_policy_v1" "crear_base" {
  for_each = local.con_base

  metadata {
    name      = "crear-la-base"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector {
      match_expressions {
        key      = "cnpg.io/jobRole"
        operator = "Exists"
      }
    }
    policy_types = ["Egress"]
    egress {
      dynamic "to" {
        for_each = local.api_kubernetes.direcciones
        content {
          ip_block { cidr = "${to.value}/32" }
        }
      }
      dynamic "ports" {
        for_each = local.api_kubernetes.puertos
        content { port = ports.value }
      }
    }
    egress {
      to {
        pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
      }
      ports { port = "5432" }
    }
  }
}

# Cada base: la usan los suyos, el operador la vigila, y entre ellas se copian (5432) y se preguntan si siguen ahí
# (8000). Sin lo segundo, una primaria que deja de ver a Kubernetes no sabe si se quedó sola, y se detiene por si acaso:
# así pasó en el laboratorio antes de abrir ese puerto.
resource "kubernetes_network_policy_v1" "base" {
  for_each = local.con_base

  metadata {
    name      = "usar-la-base"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
    policy_types = ["Ingress", "Egress"]
    ingress {
      from {
        pod_selector {}
      }
      ports { port = "5432" }
    }
    ingress {
      from {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = "operador-bd" } }
      }
      ports { port = "8000" }
      ports { port = "5432" }
    }
    ingress {
      from {
        pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
      }
      ports { port = "8000" }
    }
    egress {
      to {
        pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
      }
      ports { port = "5432" }
      ports { port = "8000" }
    }
  }
}

resource "kubernetes_network_policy_v1" "a_la_base" {
  for_each = merge({ acuse = "acuse" }, { for banco in keys(var.bancos) : banco => "banco" })

  metadata {
    name      = "ir-a-la-base"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "app.kubernetes.io/name" = each.value } }
    policy_types = ["Egress"]
    egress {
      to {
        pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
      }
      ports { port = "5432" }
    }
  }
}

# El operador recibe los avisos de validación de Kubernetes y vigila las bases de todos.
resource "kubernetes_network_policy_v1" "operador" {
  metadata {
    name      = "vigilar-las-bases"
    namespace = kubernetes_namespace_v1.espacio["operador-bd"].metadata[0].name
  }
  spec {
    pod_selector {}
    policy_types = ["Ingress", "Egress"]
    ingress {
      ports { port = "9443" }
    }
    egress {
      to {
        namespace_selector {
          match_expressions {
            key      = "kubernetes.io/metadata.name"
            operator = "In"
            values   = local.con_base
          }
        }
        pod_selector { match_labels = { "cnpg.io/podRole" = "instance" } }
      }
      ports { port = "8000" }
      ports { port = "5432" }
    }
  }
}

# ------------------------------------------------------------------------------------------------ red: el servicio

# La entrada es pública (en el laboratorio, por un puerto del nodo). Qué se acepta lo decide la API.
resource "kubernetes_network_policy_v1" "entrada" {
  metadata {
    name      = "pedir-trabajos"
    namespace = kubernetes_namespace_v1.espacio["acuse"].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "app.kubernetes.io/component" = "api" } }
    policy_types = ["Ingress"]
    ingress {
      ports { port = "8000" }
    }
  }
}

# Cada despachador llega a SU banco y a ningún otro.
resource "kubernetes_network_policy_v1" "despachar" {
  for_each = var.bancos

  metadata {
    name      = "despachar-a-${each.key}"
    namespace = kubernetes_namespace_v1.espacio["acuse"].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "acuse/canal" = each.key } }
    policy_types = ["Egress"]
    egress {
      to {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = each.key } }
        pod_selector { match_labels = { "app.kubernetes.io/name" = "banco" } }
      }
      ports { port = "8000" }
    }
  }
}

resource "kubernetes_network_policy_v1" "recibir" {
  for_each = var.bancos

  metadata {
    name      = "recibir-de-acuse"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "app.kubernetes.io/name" = "banco" } }
    policy_types = ["Ingress"]
    ingress {
      from {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = "acuse" } }
        pod_selector { match_labels = { "acuse/canal" = each.key } }
      }
      ports { port = "8000" }
    }
  }
}

# ⚠️ Ésta es la que se borra a mano en el laboratorio. Sin ella el banco sigue recibiendo y contestando 202, y ningún
# acuse regresa: del lado de quien manda todo se ve bien.
resource "kubernetes_network_policy_v1" "acusar" {
  for_each = var.bancos

  metadata {
    name      = "acusar-a-acuse"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  spec {
    pod_selector { match_labels = { "app.kubernetes.io/name" = "banco" } }
    policy_types = ["Egress"]
    egress {
      to {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = "acuse" } }
        pod_selector { match_labels = { "app.kubernetes.io/component" = "api" } }
      }
      ports { port = "8000" }
    }
  }
}

# ------------------------------------------------------------------------------------------------ red: observar

# Sólo se mide lo nuestro: los bancos y sus bases son ajenos.
resource "kubernetes_network_policy_v1" "medir" {
  for_each = {
    servicio = { etiqueta = { "app.kubernetes.io/name" = "acuse" }, puerto = "8000" }
    base     = { etiqueta = { "cnpg.io/podRole" = "instance" }, puerto = "9187" }
  }

  metadata {
    name      = "medir-${each.key}"
    namespace = kubernetes_namespace_v1.espacio["acuse"].metadata[0].name
  }
  spec {
    pod_selector { match_labels = each.value.etiqueta }
    policy_types = ["Ingress"]
    ingress {
      from {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = "observatorio" } }
      }
      ports { port = each.value.puerto }
    }
  }
}

resource "kubernetes_network_policy_v1" "observar" {
  metadata {
    name      = "medir-y-mostrar"
    namespace = kubernetes_namespace_v1.espacio["observatorio"].metadata[0].name
  }
  spec {
    pod_selector {}
    policy_types = ["Ingress", "Egress"]
    # Sin «from» a propósito: se miran desde esta máquina, por un puerto del nodo.
    ingress {
      ports { port = "9090" } # Prometheus
      ports { port = "3000" } # Grafana
    }
    egress {
      to {
        namespace_selector { match_labels = { "kubernetes.io/metadata.name" = "acuse" } }
      }
      ports { port = "8000" }
      ports { port = "9187" }
    }
    egress {
      to {
        pod_selector {}
      }
      ports { port = "9090" }
    }
  }
}
