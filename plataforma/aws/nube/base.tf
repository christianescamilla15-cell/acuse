# La base. La regla del servicio es la misma que en el laboratorio: un «aceptado» ya está escrito en dos lugares. Aquí son
# dos zonas, y la copia es síncrona.

resource "aws_db_subnet_group" "base" {
  name       = "${var.nombre}-base"
  subnet_ids = [for s in aws_subnet.base : s.id]
}

resource "aws_security_group" "base" {
  name        = "${var.nombre}-base"
  description = "PostgreSQL: entra el cluster, no sale nadie"
  vpc_id      = aws_vpc.esta.id
}

resource "aws_vpc_security_group_ingress_rule" "base" {
  security_group_id            = aws_security_group.base.id
  description                  = "PostgreSQL desde los nodos"
  referenced_security_group_id = aws_eks_cluster.este.vpc_config[0].cluster_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_db_parameter_group" "base" {
  name   = "${var.nombre}-pg${split(".", var.version_postgres)[0]}"
  family = "postgres${split(".", var.version_postgres)[0]}"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }
  parameter {
    name  = "log_lock_waits"
    value = "1"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "base" {
  name              = "/aws/rds/instance/${var.nombre}/postgresql"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.plataforma.arn
}

resource "aws_db_instance" "base" {
  identifier     = var.nombre
  engine         = "postgres"
  engine_version = var.version_postgres
  instance_class = var.clase_bd
  db_name        = "acuse"

  multi_az               = true
  db_subnet_group_name   = aws_db_subnet_group.base.name
  vpc_security_group_ids = [aws_security_group.base.id]
  parameter_group_name   = aws_db_parameter_group.base.name
  publicly_accessible    = false
  ca_cert_identifier     = "rds-ca-rsa2048-g1"

  allocated_storage     = var.disco_bd_gb
  max_allocated_storage = var.disco_bd_gb * 5
  storage_type          = "gp3"
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.datos.arn

  # La contraseña maestra la genera y la rota RDS, y nunca pasa por aquí. El servicio tiene la suya (secretos.tf).
  username                      = "administra"
  manage_master_user_password   = true
  master_user_secret_kms_key_id = aws_kms_key.datos.key_id

  # Regresar a cualquier segundo de los últimos 35 días. Borrar la base no borra sus respaldos.
  backup_retention_period   = 35
  backup_window             = "08:00-09:00"
  maintenance_window        = "sun:09:30-sun:10:30"
  copy_tags_to_snapshot     = true
  delete_automated_backups  = var.desechable
  deletion_protection       = !var.desechable
  skip_final_snapshot       = var.desechable
  final_snapshot_identifier = "${var.nombre}-despedida"

  auto_minor_version_upgrade      = false # la versión cambia con un commit, cuando el laboratorio ya la rompió
  apply_immediately               = false
  enabled_cloudwatch_logs_exports = ["postgresql"]
  performance_insights_enabled    = true
  performance_insights_kms_key_id = aws_kms_key.datos.arn

  depends_on = [aws_cloudwatch_log_group.base]
}
