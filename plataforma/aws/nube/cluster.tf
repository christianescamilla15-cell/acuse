# El clúster. Su puerta de control no está en internet: se administra desde adentro de la red.

resource "aws_iam_role" "cluster" {
  name = "${var.nombre}-cluster"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "eks.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "cluster" {
  role       = aws_iam_role.cluster.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_cloudwatch_log_group" "cluster" {
  name              = "/aws/eks/${var.nombre}/cluster"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.plataforma.arn
}

resource "aws_eks_cluster" "este" {
  name                          = var.nombre
  version                       = var.version_kubernetes
  role_arn                      = aws_iam_role.cluster.arn
  enabled_cluster_log_types     = ["api", "audit", "authenticator", "controllerManager", "scheduler"]
  bootstrap_self_managed_addons = false
  deletion_protection           = !var.desechable

  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = false
  }

  vpc_config {
    subnet_ids              = [for s in aws_subnet.nodos : s.id]
    endpoint_private_access = true
    endpoint_public_access  = false
  }

  encryption_config {
    resources = ["secrets"]
    provider {
      key_arn = aws_kms_key.plataforma.arn
    }
  }

  # Al vencer el soporte normal, EKS actualiza en vez de cobrar seis veces lo normal por la versión vieja.
  upgrade_policy {
    support_type = "STANDARD"
  }

  depends_on = [aws_iam_role_policy_attachment.cluster, aws_cloudwatch_log_group.cluster]
}

resource "aws_eks_access_entry" "administra" {
  for_each      = var.administradores
  cluster_name  = aws_eks_cluster.este.name
  principal_arn = each.value
}

resource "aws_eks_access_policy_association" "administra" {
  for_each      = var.administradores
  cluster_name  = aws_eks_cluster.este.name
  principal_arn = aws_eks_access_entry.administra[each.key].principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
  access_scope {
    type = "cluster"
  }
}

# Los nodos sólo saben ser nodos: bajar imágenes y presentarse al clúster. Lo que necesita cada proceso va en su identidad.
resource "aws_iam_role" "nodos" {
  name = "${var.nombre}-nodos"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy_attachment" "nodos" {
  for_each   = toset(["AmazonEKSWorkerNodePolicy", "AmazonEC2ContainerRegistryPullOnly"])
  role       = aws_iam_role.nodos.name
  policy_arn = "arn:aws:iam::aws:policy/${each.value}"
}

resource "aws_launch_template" "nodos" {
  name                   = "${var.nombre}-nodos"
  update_default_version = true

  # Con un salto, sólo el nodo alcanza sus propias credenciales; un pod no.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = 50
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  tag_specifications {
    resource_type = "instance"
    tags          = { Name = "${var.nombre}-nodo", proyecto = var.nombre }
  }
}

resource "aws_eks_node_group" "nodos" {
  cluster_name    = aws_eks_cluster.este.name
  node_group_name = "servicio"
  node_role_arn   = aws_iam_role.nodos.arn
  subnet_ids      = [for s in aws_subnet.nodos : s.id]
  ami_type        = "AL2023_x86_64_STANDARD"
  instance_types  = [var.nodos.tipo]

  scaling_config {
    min_size     = var.nodos.minimo
    desired_size = var.nodos.minimo
    max_size     = var.nodos.maximo
  }
  update_config {
    max_unavailable = 1
  }
  launch_template {
    id      = aws_launch_template.nodos.id
    version = aws_launch_template.nodos.latest_version
  }

  # Cuántos hay en un momento dado lo decide la carga, no este archivo.
  lifecycle {
    ignore_changes = [scaling_config[0].desired_size]
  }
  depends_on = [aws_iam_role_policy_attachment.nodos, aws_eks_addon.red]
}

resource "aws_iam_role" "red_pods" {
  name = "${var.nombre}-red-pods"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
    }]
  })
}

resource "aws_iam_role_policy_attachment" "red_pods" {
  role       = aws_iam_role.red_pods.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy"
}

# Sin esto encendido, las reglas de red de Kubernetes se aceptan, se ven bien en una lista y no cierran nada.
resource "aws_eks_addon" "red" {
  cluster_name         = aws_eks_cluster.este.name
  addon_name           = "vpc-cni"
  configuration_values = jsonencode({ enableNetworkPolicy = "true" })
  pod_identity_association {
    role_arn        = aws_iam_role.red_pods.arn
    service_account = "aws-node"
  }
  depends_on = [aws_iam_role_policy_attachment.red_pods, aws_eks_addon.identidad]
}

resource "aws_eks_addon" "identidad" {
  cluster_name = aws_eks_cluster.este.name
  addon_name   = "eks-pod-identity-agent"
}

# Estos sí necesitan un nodo donde correr.
resource "aws_eks_addon" "pieza" {
  for_each     = toset(["coredns", "kube-proxy", "metrics-server", "aws-secrets-store-csi-driver-provider"])
  cluster_name = aws_eks_cluster.este.name
  addon_name   = each.value
  depends_on   = [aws_eks_node_group.nodos]
}
