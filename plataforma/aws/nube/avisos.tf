# Las alarmas del servicio viven en Prometheus (plataforma/observabilidad). Éstas son de lo que hay debajo, y del dinero.

resource "aws_sns_topic" "avisos" {
  name              = "${var.nombre}-avisos"
  kms_master_key_id = aws_kms_key.plataforma.arn
}

resource "aws_sns_topic_subscription" "correo" {
  topic_arn = aws_sns_topic.avisos.arn
  protocol  = "email"
  endpoint  = var.correo_avisos
}

resource "aws_sns_topic_policy" "avisos" {
  arn = aws_sns_topic.avisos.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SoloServiciosDeEstaCuenta"
      Effect    = "Allow"
      Principal = { Service = ["cloudwatch.amazonaws.com", "events.rds.amazonaws.com", "budgets.amazonaws.com", "backup.amazonaws.com"] }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.avisos.arn
      Condition = { StringEquals = { "aws:SourceAccount" = local.cuenta } }
    }]
  })
}

locals {
  alarmas = {
    base-sin-disco = {
      que     = "A la base le queda menos del 15 % del disco inicial", medida = "FreeStorageSpace"
      compara = "LessThanThreshold", limite = var.disco_bd_gb * 1024 * 1024 * 1024 * 0.15, estadistica = "Minimum"
    }
    base-sin-memoria = {
      que     = "A la base le quedan menos de 256 MB de memoria", medida = "FreeableMemory"
      compara = "LessThanThreshold", limite = 256 * 1024 * 1024, estadistica = "Minimum"
    }
    base-disco-lento = {
      que     = "Escribir en la base tarda más de 50 ms", medida = "WriteLatency"
      compara = "GreaterThanThreshold", limite = 0.05, estadistica = "Average"
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "base" {
  for_each            = local.alarmas
  alarm_name          = "${var.nombre}-${each.key}"
  alarm_description   = "${each.value.que}. Qué hacer: RUNBOOK.md, sección «La base en AWS»."
  namespace           = "AWS/RDS"
  metric_name         = each.value.medida
  dimensions          = { DBInstanceIdentifier = aws_db_instance.base.identifier }
  statistic           = each.value.estadistica
  comparison_operator = each.value.compara
  threshold           = each.value.limite
  period              = 60
  evaluation_periods  = 5
  treat_missing_data  = "breaching" # una base que ya no se mide no está sana: está callada
  alarm_actions       = [aws_sns_topic.avisos.arn]
  ok_actions          = [aws_sns_topic.avisos.arn]
}

resource "aws_db_event_subscription" "base" {
  name             = "${var.nombre}-base"
  sns_topic        = aws_sns_topic.avisos.arn
  source_type      = "db-instance"
  source_ids       = [aws_db_instance.base.identifier]
  event_categories = ["availability", "failover", "failure", "low storage", "maintenance", "recovery"]
}

resource "aws_backup_vault_notifications" "este" {
  backup_vault_name   = aws_backup_vault.este.name
  sns_topic_arn       = aws_sns_topic.avisos.arn
  backup_vault_events = ["BACKUP_JOB_FAILED", "RESTORE_JOB_COMPLETED"]
}

resource "aws_budgets_budget" "mes" {
  name         = "${var.nombre}-mes"
  budget_type  = "COST"
  limit_amount = tostring(var.tope_mensual_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator       = "GREATER_THAN"
    notification_type         = "ACTUAL"
    threshold                 = 80
    threshold_type            = "PERCENTAGE"
    subscriber_sns_topic_arns = [aws_sns_topic.avisos.arn]
  }
  notification {
    comparison_operator       = "GREATER_THAN"
    notification_type         = "FORECASTED"
    threshold                 = 100
    threshold_type            = "PERCENTAGE"
    subscriber_sns_topic_arns = [aws_sns_topic.avisos.arn]
  }
}
