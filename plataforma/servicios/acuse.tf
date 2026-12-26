# El producto y su base.

locals {
  espacio_acuse = kubernetes_namespace_v1.espacio["acuse"].metadata[0].name
  direccion_api = "http://acuse-api.${local.espacio_acuse}.svc:8000"

  redes = [
    kubernetes_network_policy_v1.nombres, kubernetes_network_policy_v1.api_kubernetes,
    kubernetes_network_policy_v1.crear_base, kubernetes_network_policy_v1.base, kubernetes_network_policy_v1.a_la_base,
    kubernetes_network_policy_v1.entrada, kubernetes_network_policy_v1.despachar, kubernetes_network_policy_v1.recibir,
    kubernetes_network_policy_v1.acusar, kubernetes_network_policy_v1.medir,
  ]
}

# Quien verifica las tiene todas; cada banco, sólo la suya (bancos.tf). Con los atributos «_wo» el valor viaja al clúster
# y no queda en el estado; el laboratorio lo comprueba buscándolo ahí.
resource "kubernetes_secret_v1" "llaves_acuses" {
  metadata {
    name      = "llaves-acuses"
    namespace = local.espacio_acuse
  }
  data_wo          = var.llaves_acuses
  data_wo_revision = var.revision_llaves
}

resource "kubernetes_secret_v1" "llaves_clientes" {
  metadata {
    name      = "llaves-clientes"
    namespace = local.espacio_acuse
  }
  data_wo          = var.llaves_clientes
  data_wo_revision = var.revision_llaves
}

# Tres instancias y confirmación síncrona: un «aceptado» ya está escrito en dos nodos. Si no hay una réplica que
# confirme, la base prefiere no aceptar. La contraseña la genera el operador y nunca sale del clúster.
resource "helm_release" "base_acuse" {
  name      = "acuse-bd"
  chart     = "${path.module}/../charts/basedatos"
  namespace = local.espacio_acuse
  values = [yamlencode({
    nombre     = "acuse-bd"
    instancias = 3
    sincronas  = 1
    medir      = true
  })]

  depends_on = [helm_release.operador, local.redes]
}

resource "helm_release" "acuse" {
  name      = "acuse"
  chart     = "${path.module}/../charts/acuse"
  namespace = local.espacio_acuse

  # Si la versión nueva no queda sana en este tiempo, Helm regresa a la anterior. Mientras tanto la anterior atiende.
  atomic          = true
  cleanup_on_fail = true
  timeout         = var.espera_despliegue_s
  max_history     = 5

  values = [yamlencode({
    imagen      = { etiqueta = var.version_acuse }
    api         = { puertoNodo = 30080 }
    despachador = { arriendoS = var.arriendo_s }
    baseDatos   = { secreto = "acuse-bd-app" }
    llavesAcuses = {
      secreto  = kubernetes_secret_v1.llaves_acuses.metadata[0].name
      revision = var.revision_llaves
    }
    llavesClientes = { secreto = kubernetes_secret_v1.llaves_clientes.metadata[0].name }
    rutas = {
      canales = {
        for nombre, banco in var.bancos : nombre => {
          url           = "http://banco.${nombre}.svc:8000/v1/liquidaciones"
          plazo_acuse_s = banco.plazo_acuse_s
        }
      }
      reglas = [
        for i, nombre in sort(keys(var.bancos)) : {
          nombre    = "a-${nombre}"
          canal     = nombre
          cuando    = { destino = var.bancos[nombre].destino }
          prioridad = (i + 1) * 10
        }
      ]
    }
  })]

  depends_on = [helm_release.base_acuse, local.redes]
}
