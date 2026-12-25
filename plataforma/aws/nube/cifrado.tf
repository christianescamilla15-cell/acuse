# Dos llaves con dos dueños: «datos» abre lo que el servicio guarda; «plataforma», lo que lo hace correr.

locals {
  administra_la_cuenta = {
    Sid       = "LaCuentaDecide"
    Effect    = "Allow"
    Principal = { AWS = "arn:aws:iam::${local.cuenta}:root" }
    Action    = "kms:*"
    Resource  = "*"
  }
}

resource "aws_kms_key" "datos" {
  description             = "${var.nombre}: base, respaldos y secretos"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = jsonencode({ Version = "2012-10-17", Statement = [local.administra_la_cuenta] })
}

resource "aws_kms_alias" "datos" {
  name          = "alias/${var.nombre}-datos"
  target_key_id = aws_kms_key.datos.key_id
}

resource "aws_kms_key" "plataforma" {
  description             = "${var.nombre}: clúster, imágenes, bitácoras y avisos"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      local.administra_la_cuenta,
      {
        Sid       = "Bitacoras"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
        Resource  = "*"
        Condition = { ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${local.cuenta}:log-group:*" } }
      },
      {
        Sid       = "QuienPublicaAvisos"
        Effect    = "Allow"
        Principal = { Service = ["cloudwatch.amazonaws.com", "events.rds.amazonaws.com", "budgets.amazonaws.com", "backup.amazonaws.com"] }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey*"]
        Resource  = "*"
        Condition = { StringEquals = { "aws:SourceAccount" = local.cuenta } }
      },
    ]
  })
}

resource "aws_kms_alias" "plataforma" {
  name          = "alias/${var.nombre}-plataforma"
  target_key_id = aws_kms_key.plataforma.key_id
}
