# Quién puede leer qué. Cada proceso entra con su propia identidad y sólo abre lo suyo: quien se meta a un despachador
# puede mandar pagos, pero no firmar el acuse que los da por entregados ni pedir uno nuevo como si fuera un cliente.

locals {
  llaves_acuses = [for s in aws_secretsmanager_secret.llave_acuses : s.arn]
  identidades = {
    api         = concat([aws_secretsmanager_secret.conexion.arn, aws_secretsmanager_secret.llaves_clientes.arn], local.llaves_acuses)
    despachador = [aws_secretsmanager_secret.conexion.arn]
    migracion   = [aws_secretsmanager_secret.conexion.arn, aws_db_instance.base.master_user_secret[0].secret_arn]
  }
}

resource "aws_iam_role" "proceso" {
  for_each = local.identidades
  name     = "${var.nombre}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Condition = {
        StringEquals = {
          "aws:RequestTag/kubernetes-namespace"       = "acuse"
          "aws:RequestTag/kubernetes-service-account" = "acuse-${each.key}"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "proceso" {
  for_each = local.identidades
  name     = "leer-lo-suyo"
  role     = aws_iam_role.proceso[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
        Resource = each.value
      },
      {
        Effect    = "Allow"
        Action    = "kms:Decrypt"
        Resource  = aws_kms_key.datos.arn
        Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${var.region}.amazonaws.com" } }
      },
    ]
  })
}

resource "aws_eks_pod_identity_association" "proceso" {
  for_each        = local.identidades
  cluster_name    = aws_eks_cluster.este.name
  namespace       = "acuse"
  service_account = "acuse-${each.key}"
  role_arn        = aws_iam_role.proceso[each.key].arn
}

# GitHub publica imágenes sin guardar ninguna llave de AWS: demuestra quién es en cada corrida, y sólo desde main.
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "publicar" {
  name                 = "${var.nombre}-publicar-imagenes"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.repositorio}:ref:refs/heads/main"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "publicar" {
  name = "una-sola-imagen"
  role = aws_iam_role.publicar.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # Sin este permiso no se puede publicar nada, y AWS no deja limitarlo a un repositorio. Lo que da dura 12 horas y sólo
      # abre lo que permite la regla de abajo.
      # nosemgrep: terraform.lang.security.iam.no-iam-creds-exposure.no-iam-creds-exposure
      { Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload", "ecr:GetDownloadUrlForLayer",
          "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.acuse.arn
      },
    ]
  })
}
