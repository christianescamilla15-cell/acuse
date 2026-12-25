# Una etiqueta publicada no se puede volver a escribir: la imagen que pasó las pruebas es la que corre.
resource "aws_ecr_repository" "acuse" {
  name                 = var.nombre
  image_tag_mutability = "IMMUTABLE"
  force_delete         = var.desechable
  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.plataforma.arn
  }
}

resource "aws_ecr_lifecycle_policy" "acuse" {
  repository = aws_ecr_repository.acuse.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Las últimas 50 alcanzan para regresar a cualquier versión reciente"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 50 }
      action       = { type = "expire" }
    }]
  })
}
