# Tres capas en tres zonas: «publica» sólo tiene las salidas (NAT), «nodos» corre el servicio y «base» no va a ningún lado.

data "aws_availability_zones" "estas" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  zonas = { for i, zona in slice(sort(data.aws_availability_zones.estas.names), 0, 3) : zona => i }

  # La única salida del servicio: las direcciones que dio cada banco.
  destinos = toset(flatten([for banco in values(var.bancos) : tolist(banco.direcciones)]))
  salidas = {
    for par in setproduct(keys(local.zonas), local.destinos) : "${par[0]} a ${par[1]}" => { zona = par[0], destino = par[1] }
  }

  # Sin salida a internet, lo que el clúster necesita de AWS llega por dentro.
  servicios_aws = toset(["ec2", "ecr.api", "ecr.dkr", "eks", "eks-auth", "kms", "logs", "secretsmanager", "sts"])
}

resource "aws_vpc" "esta" {
  cidr_block           = var.red
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.nombre }
}

# El grupo que AWS pone por omisión deja hablar a todos con todos. Vacío, quien lo use por descuido no habla con nadie.
resource "aws_default_security_group" "cerrado" {
  vpc_id = aws_vpc.esta.id
  tags   = { Name = "${var.nombre}-por-omision-cerrado" }
}

resource "aws_subnet" "publica" {
  for_each                = local.zonas
  vpc_id                  = aws_vpc.esta.id
  availability_zone       = each.key
  cidr_block              = cidrsubnet(var.red, 8, each.value)
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.nombre}-publica-${each.key}" }
}

resource "aws_subnet" "nodos" {
  for_each          = local.zonas
  vpc_id            = aws_vpc.esta.id
  availability_zone = each.key
  cidr_block        = cidrsubnet(var.red, 4, each.value + 1)
  tags              = { Name = "${var.nombre}-nodos-${each.key}", "kubernetes.io/role/internal-elb" = "1" }
}

resource "aws_subnet" "base" {
  for_each          = local.zonas
  vpc_id            = aws_vpc.esta.id
  availability_zone = each.key
  cidr_block        = cidrsubnet(var.red, 8, each.value + 8)
  tags              = { Name = "${var.nombre}-base-${each.key}" }
}

resource "aws_internet_gateway" "esta" {
  vpc_id = aws_vpc.esta.id
  tags   = { Name = var.nombre }
}

resource "aws_route_table" "publica" {
  vpc_id = aws_vpc.esta.id
  tags   = { Name = "${var.nombre}-publica" }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.publica.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.esta.id
}

resource "aws_route_table_association" "publica" {
  for_each       = aws_subnet.publica
  subnet_id      = each.value.id
  route_table_id = aws_route_table.publica.id
}

# Una por zona: si se cae una, las otras dos siguen llegando a los bancos. Sus direcciones no cambian, y son las que cada
# banco apunta de su lado.
resource "aws_eip" "salida" {
  for_each = local.zonas
  domain   = "vpc"
  tags     = { Name = "${var.nombre}-salida-${each.key}" }
}

resource "aws_nat_gateway" "salida" {
  for_each      = local.zonas
  allocation_id = aws_eip.salida[each.key].id
  subnet_id     = aws_subnet.publica[each.key].id
  tags          = { Name = "${var.nombre}-${each.key}" }
  depends_on    = [aws_route.internet]
}

resource "aws_route_table" "nodos" {
  for_each = local.zonas
  vpc_id   = aws_vpc.esta.id
  tags     = { Name = "${var.nombre}-nodos-${each.key}" }
}

resource "aws_route_table_association" "nodos" {
  for_each       = local.zonas
  subnet_id      = aws_subnet.nodos[each.key].id
  route_table_id = aws_route_table.nodos[each.key].id
}

# Aquí está la decisión: no existe la ruta 0.0.0.0/0. Quien se meta a un pod no tiene por dónde sacar los datos, aunque
# alguien haya borrado las reglas de red de Kubernetes.
resource "aws_route" "a_un_banco" {
  for_each               = local.salidas
  route_table_id         = aws_route_table.nodos[each.value.zona].id
  destination_cidr_block = each.value.destino
  nat_gateway_id         = aws_nat_gateway.salida[each.value.zona].id
}

resource "aws_route_table" "base" {
  vpc_id = aws_vpc.esta.id
  tags   = { Name = "${var.nombre}-base-sin-salida" }
}

resource "aws_route_table_association" "base" {
  for_each       = aws_subnet.base
  subnet_id      = each.value.id
  route_table_id = aws_route_table.base.id
}

resource "aws_security_group" "servicios_aws" {
  name        = "${var.nombre}-servicios-aws"
  description = "Entrada a los servicios de AWS desde los nodos"
  vpc_id      = aws_vpc.esta.id
}

resource "aws_vpc_security_group_ingress_rule" "servicios_aws" {
  for_each          = aws_subnet.nodos
  security_group_id = aws_security_group.servicios_aws.id
  description       = "HTTPS desde los nodos de ${each.key}"
  cidr_ipv4         = each.value.cidr_block
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# Por estas puertas sólo pasa gente de esta cuenta. Si no, servirían para copiar datos a la cuenta de alguien más.
resource "aws_vpc_endpoint" "servicio" {
  for_each            = local.servicios_aws
  vpc_id              = aws_vpc.esta.id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  subnet_ids          = [for s in aws_subnet.nodos : s.id]
  security_group_ids  = [aws_security_group.servicios_aws.id]
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = "*"
      Action    = "*"
      Resource  = "*"
      Condition = { StringEquals = { "aws:PrincipalAccount" = local.cuenta } }
    }]
  })
  tags = { Name = "${var.nombre}-${each.key}" }
}

# Las capas de las imágenes bajan de una cubeta de ECR. De S3 no hace falta nada más, así que no se abre nada más.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.esta.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [for t in aws_route_table.nodos : t.id]
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = "*"
      Action    = "s3:GetObject"
      Resource  = "arn:aws:s3:::prod-${var.region}-starport-layer-bucket/*"
    }]
  })
  tags = { Name = "${var.nombre}-s3" }
}

resource "aws_cloudwatch_log_group" "red" {
  name              = "/acuse/${var.nombre}/red"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.plataforma.arn
}

resource "aws_iam_role" "bitacora_red" {
  name = "${var.nombre}-bitacora-red"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "vpc-flow-logs.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.cuenta } }
    }]
  })
}

resource "aws_iam_role_policy" "bitacora_red" {
  name = "escribir"
  role = aws_iam_role.bitacora_red.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = "${aws_cloudwatch_log_group.red.arn}:*"
    }]
  })
}

resource "aws_flow_log" "red" {
  vpc_id                   = aws_vpc.esta.id
  traffic_type             = "ALL"
  log_destination          = aws_cloudwatch_log_group.red.arn
  iam_role_arn             = aws_iam_role.bitacora_red.arn
  max_aggregation_interval = 60
  tags                     = { Name = var.nombre }
}
