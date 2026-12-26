# Nada de esto queda en el estado: las llaves llegan por una variable efímera, la contraseña nace en el momento, y las dos
# se escriben con atributos de sólo escritura. El ensayo las busca en el estado para comprobarlo.

ephemeral "random_password" "servicio" {
  length  = 40
  special = false # va dentro de una dirección de conexión
}

resource "aws_secretsmanager_secret" "conexion" {
  name                    = "${var.nombre}/base/conexion"
  description             = "Con qué usuario entra el servicio a su base"
  kms_key_id              = aws_kms_key.datos.arn
  recovery_window_in_days = var.desechable ? 0 : 30
}

resource "aws_secretsmanager_secret_version" "conexion" {
  secret_id                = aws_secretsmanager_secret.conexion.id
  secret_string_wo_version = var.revision_clave_bd
  secret_string_wo = jsonencode({
    uri = "postgresql://acuse:${ephemeral.random_password.servicio.result}@${aws_db_instance.base.endpoint}/${aws_db_instance.base.db_name}?sslmode=verify-full"
  })
}

resource "aws_secretsmanager_secret" "llave_acuses" {
  for_each                = var.bancos
  name                    = "${var.nombre}/acuses/${each.key}"
  description             = "Con qué llave firma sus acuses ${each.key}"
  kms_key_id              = aws_kms_key.datos.arn
  recovery_window_in_days = var.desechable ? 0 : 30
}

resource "aws_secretsmanager_secret_version" "llave_acuses" {
  for_each                 = var.bancos
  secret_id                = aws_secretsmanager_secret.llave_acuses[each.key].id
  secret_string_wo         = var.llaves_acuses[each.key]
  secret_string_wo_version = var.revision_llaves
}

# Todas juntas porque las lee un solo proceso: la API es la única que comprueba quién pide.
resource "aws_secretsmanager_secret" "llaves_clientes" {
  name                    = "${var.nombre}/clientes"
  description             = "Con qué llave firma sus peticiones cada cliente, y operación"
  kms_key_id              = aws_kms_key.datos.arn
  recovery_window_in_days = var.desechable ? 0 : 30
}

resource "aws_secretsmanager_secret_version" "llaves_clientes" {
  secret_id                = aws_secretsmanager_secret.llaves_clientes.id
  secret_string_wo         = jsonencode(var.llaves_clientes)
  secret_string_wo_version = var.revision_llaves
}
