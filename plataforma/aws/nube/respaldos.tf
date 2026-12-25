# Tres réplicas copian también los errores. Esto es lo otro: copias que nadie puede borrar antes de tiempo, y una prueba
# semanal de que sirven para volver.

resource "aws_backup_vault" "este" {
  name          = var.nombre
  kms_key_arn   = aws_kms_key.datos.arn
  force_destroy = var.desechable
}

resource "aws_backup_vault_lock_configuration" "este" {
  count              = var.desechable ? 0 : 1
  backup_vault_name  = aws_backup_vault.este.name
  min_retention_days = 30
  max_retention_days = 400
}

resource "aws_iam_role" "respaldos" {
  name = "${var.nombre}-respaldos"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "backup.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.cuenta } }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "respaldos" {
  for_each   = toset(["AWSBackupServiceRolePolicyForBackup", "AWSBackupServiceRolePolicyForRestores"])
  role       = aws_iam_role.respaldos.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/${each.value}"
}

resource "aws_backup_plan" "base" {
  name = "${var.nombre}-base"

  rule {
    rule_name         = "diario"
    target_vault_name = aws_backup_vault.este.name
    schedule          = "cron(0 10 * * ? *)"
    start_window      = 60
    completion_window = 240
    lifecycle {
      delete_after = 35
    }
  }
  rule {
    rule_name         = "mensual"
    target_vault_name = aws_backup_vault.este.name
    schedule          = "cron(0 12 1 * ? *)"
    start_window      = 60
    completion_window = 240
    lifecycle {
      delete_after = 365
    }
  }
}

resource "aws_backup_selection" "base" {
  name         = "${var.nombre}-base"
  plan_id      = aws_backup_plan.base.id
  iam_role_arn = aws_iam_role.respaldos.arn
  resources    = [aws_db_instance.base.arn]
}

resource "aws_backup_restore_testing_plan" "base" {
  name                = "${replace(var.nombre, "-", "_")}_semanal"
  schedule_expression = "cron(0 13 ? * MON *)"
  start_window_hours  = 1
  recovery_point_selection {
    algorithm             = "LATEST_WITHIN_WINDOW"
    include_vaults        = [aws_backup_vault.este.arn]
    recovery_point_types  = ["SNAPSHOT"]
    selection_window_days = 7
  }
}

resource "aws_backup_restore_testing_selection" "base" {
  name                      = "base"
  restore_testing_plan_name = aws_backup_restore_testing_plan.base.name
  protected_resource_type   = "RDS"
  protected_resource_arns   = [aws_db_instance.base.arn]
  iam_role_arn              = aws_iam_role.respaldos.arn
  validation_window_hours   = 1
  restore_metadata_overrides = {
    dbSubnetGroupName   = aws_db_subnet_group.base.name
    vpcSecurityGroupIds = jsonencode([aws_security_group.base.id])
    publiclyAccessible  = "false"
    multiAz             = "false"
  }
}
