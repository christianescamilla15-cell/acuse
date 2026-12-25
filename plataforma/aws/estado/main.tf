# Dónde vive el estado de la pila «nube». Va aparte porque alguien tiene que existir primero: se aplica una vez, con
# estado local, y no se vuelve a tocar.
terraform {
  required_version = "~> 1.17"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.75.0"
    }
  }
}

variable "region" {
  description = "Región donde se guarda el estado."
  type        = string
  default     = "mx-central-1"
}

variable "cubeta" {
  description = "Nombre de la cubeta. Es único en todo S3, así que conviene llevar el número de cuenta."
  type        = string
}

variable "desechable" {
  description = "Sólo para ensayos: deja que `destroy` borre la cubeta con todo y sus versiones."
  type        = bool
  default     = false
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { proyecto = "acuse", pila = "estado", administrado = "terraform" }
  }
}

resource "aws_kms_key" "estado" {
  description             = "Cifra el estado de Terraform de Acuse"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_s3_bucket" "estado" {
  bucket        = var.cubeta
  force_destroy = var.desechable
}

# Cada `apply` deja la versión anterior: un estado dañado se recupera, no se reconstruye a mano.
resource "aws_s3_bucket_versioning" "estado" {
  bucket = aws_s3_bucket.estado.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id
  rule {
    bucket_key_enabled = true
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.estado.arn
    }
  }
}

resource "aws_s3_bucket_public_access_block" "estado" {
  bucket                  = aws_s3_bucket.estado.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "estado" {
  bucket = aws_s3_bucket.estado.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "NadieSinTLS"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.estado.arn, "${aws_s3_bucket.estado.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.estado]
}

resource "aws_s3_bucket_lifecycle_configuration" "estado" {
  bucket = aws_s3_bucket.estado.id
  rule {
    id     = "versiones-viejas"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 365
    }
  }
  depends_on = [aws_s3_bucket_versioning.estado]
}

output "cubeta" {
  description = "Para el `init` de la pila «nube»: -backend-config=\"bucket=…\"."
  value       = aws_s3_bucket.estado.id
}
