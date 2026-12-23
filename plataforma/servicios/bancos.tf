# Los receptores del laboratorio. Agregar uno es agregar una entrada en `var.bancos`, y su llave: su espacio, su red, su
# base y sus despachadores salen de ahí.

resource "helm_release" "base_banco" {
  for_each = var.bancos

  name      = "banco-bd"
  chart     = "${path.module}/../charts/basedatos"
  namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  values    = [yamlencode({ nombre = "banco-bd", instancias = 1, sincronas = 0 })]

  depends_on = [helm_release.operador, local.redes]
}

resource "kubernetes_secret_v1" "llave_acuses" {
  for_each = var.bancos

  metadata {
    name      = "llave-acuses"
    namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  }
  data_wo          = { llave = var.llaves_acuses[each.key] }
  data_wo_revision = var.revision_llaves
}

resource "helm_release" "banco" {
  for_each = var.bancos

  name      = "banco"
  chart     = "${path.module}/../charts/banco"
  namespace = kubernetes_namespace_v1.espacio[each.key].metadata[0].name
  timeout   = 300

  values = [yamlencode({
    nombre    = each.key
    imagen    = { etiqueta = var.version_banco }
    urlAcuses = "${local.direccion_api}/v1/acuses"
    baseDatos = { secreto = "banco-bd-app" }
    llaveAcuses = {
      secreto  = kubernetes_secret_v1.llave_acuses[each.key].metadata[0].name
      revision = var.revision_llaves
    }
  })]

  depends_on = [helm_release.base_banco, local.redes]
}
