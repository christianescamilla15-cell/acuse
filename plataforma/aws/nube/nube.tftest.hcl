# terraform -chdir=plataforma/aws/nube test
#
# Lo que esta pila promete, comprobado sin cuenta de AWS: el proveedor es de mentira y sólo se revisa lo que se pediría.

mock_provider "aws" {
  override_during = plan

  mock_data "aws_availability_zones" {
    defaults = { names = ["mx-central-1c", "mx-central-1a", "mx-central-1b"] }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  # Los ARN de mentira tienen que parecer ARN: el proveedor los revisa antes de pedir nada.
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:mx-central-1:123456789012:key/11111111-2222-3333-4444-555555555555" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/de-mentira" }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:mx-central-1:123456789012:de-mentira" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:mx-central-1:123456789012:log-group:de-mentira" }
  }
  mock_resource "aws_backup_vault" {
    defaults = { arn = "arn:aws:backup:mx-central-1:123456789012:backup-vault:de-mentira" }
  }
  mock_resource "aws_ecr_repository" {
    defaults = { arn = "arn:aws:ecr:mx-central-1:123456789012:repository/acuse" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0", latest_version = 1 }
  }
  mock_resource "aws_eks_cluster" {
    defaults = { vpc_config = { cluster_security_group_id = "sg-0123456789abcdef0" } }
  }
  mock_resource "aws_db_instance" {
    defaults = {
      arn                = "arn:aws:rds:mx-central-1:123456789012:db:acuse"
      endpoint           = "acuse.de-mentira.mx-central-1.rds.amazonaws.com:5432"
      master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:mx-central-1:123456789012:secret:maestra" }]
    }
  }
}

mock_provider "random" {}

override_resource {
  target          = aws_secretsmanager_secret.conexion
  override_during = plan
  values          = { arn = "arn:aws:secretsmanager:mx-central-1:123456789012:secret:conexion" }
}

override_resource {
  target          = aws_secretsmanager_secret.llave_acuses["banco-norte"]
  override_during = plan
  values          = { arn = "arn:aws:secretsmanager:mx-central-1:123456789012:secret:norte" }
}

override_resource {
  target          = aws_secretsmanager_secret.llave_acuses["banco-sur"]
  override_during = plan
  values          = { arn = "arn:aws:secretsmanager:mx-central-1:123456789012:secret:sur" }
}

override_resource {
  target          = aws_secretsmanager_secret.llaves_clientes
  override_during = plan
  values          = { arn = "arn:aws:secretsmanager:mx-central-1:123456789012:secret:clientes" }
}

variables {
  bancos = {
    banco-norte = { direcciones = ["203.0.113.10/32"] }
    banco-sur   = { direcciones = ["198.51.100.0/28"] }
  }
  llaves_acuses = {
    banco-norte = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres"
    banco-sur   = "la-llave-de-prueba-del-sur-de-mas-de-32-caracteres"
  }
  llaves_clientes = {
    tienda    = "la-llave-de-prueba-de-la-tienda-de-mas-de-32-caracteres"
    operacion = "la-llave-de-prueba-de-operacion-de-mas-de-32-caracteres"
  }
  administradores = ["arn:aws:iam::123456789012:role/plataforma"]
  correo_avisos   = "guardia@example.com"
}

run "los_nodos_solo_salen_a_los_bancos" {
  command = plan

  assert {
    condition     = toset([for r in aws_route.a_un_banco : r.destination_cidr_block]) == toset(["203.0.113.10/32", "198.51.100.0/28"])
    error_message = "Los nodos tienen una ruta que no es de ningún banco."
  }
  assert {
    condition     = length(aws_route.a_un_banco) == 6 && length(aws_nat_gateway.salida) == 3
    error_message = "Cada zona necesita su propia salida a cada banco."
  }
  assert {
    condition     = alltrue([for s in aws_subnet.publica : !s.map_public_ip_on_launch])
    error_message = "Nada nace con dirección pública."
  }
}

run "las_puertas_de_aws_no_sirven_para_sacar_datos" {
  command = plan

  assert {
    condition = alltrue([
      for p in aws_vpc_endpoint.servicio :
      jsondecode(p.policy).Statement[0].Condition.StringEquals["aws:PrincipalAccount"] == "123456789012"
    ])
    error_message = "Por una puerta a AWS puede pasar gente de otra cuenta."
  }
  assert {
    condition     = jsondecode(aws_vpc_endpoint.s3.policy).Statement[*].Action == ["s3:GetObject"]
    error_message = "A S3 sólo se va a leer las capas de las imágenes."
  }
}

run "la_base_no_acepta_con_una_sola_copia" {
  command = plan

  assert {
    condition     = aws_db_instance.base.multi_az && aws_db_instance.base.backup_retention_period == 35
    error_message = "Un «aceptado» tiene que estar escrito en dos zonas, y poder regresar 35 días."
  }
  assert {
    condition = (
      aws_db_instance.base.storage_encrypted && !aws_db_instance.base.publicly_accessible
      && aws_db_instance.base.manage_master_user_password
      && anytrue([for p in aws_db_parameter_group.base.parameter : p.name == "rds.force_ssl" && p.value == "1"])
    )
    error_message = "La base va cifrada, sin puerta a internet, con TLS obligatorio y sin que nadie escriba su contraseña."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.base.from_port == 5432 && aws_vpc_security_group_ingress_rule.base.cidr_ipv4 == null
    error_message = "A la base se entra desde el clúster, no desde un rango de direcciones."
  }
}

run "nada_importante_se_borra_por_accidente" {
  command = plan

  assert {
    condition = (
      aws_db_instance.base.deletion_protection && !aws_db_instance.base.skip_final_snapshot
      && !aws_db_instance.base.delete_automated_backups && aws_eks_cluster.este.deletion_protection
    )
    error_message = "La base y el clúster tienen que resistirse a un `destroy`."
  }
  assert {
    condition     = aws_backup_vault_lock_configuration.este[0].min_retention_days == 30 && !aws_backup_vault.este.force_destroy
    error_message = "Nadie borra un respaldo antes de 30 días."
  }
  assert {
    condition     = alltrue([for s in aws_secretsmanager_secret.llave_acuses : s.recovery_window_in_days == 30])
    error_message = "Una llave borrada por error se tiene que poder recuperar."
  }
}

run "los_respaldos_se_ensayan" {
  command = plan

  assert {
    condition = (
      aws_backup_restore_testing_plan.base.schedule_expression == "cron(0 13 ? * MON *)"
      && toset(aws_backup_restore_testing_selection.base.protected_resource_arns) == toset([aws_db_instance.base.arn])
    )
    error_message = "Cada semana se restaura esta base en otra aparte."
  }
  assert {
    condition     = contains(aws_backup_vault_notifications.este.backup_vault_events, "RESTORE_JOB_COMPLETED")
    error_message = "Alguien se tiene que enterar de cómo salió la restauración."
  }
}

# Quien se meta a un despachador puede mandar pagos, pero no firmar el acuse que los da por entregados.
run "cada_proceso_abre_solo_lo_suyo" {
  command = plan

  assert {
    condition = (
      jsondecode(aws_iam_role_policy.proceso["despachador"].policy).Statement[0].Resource
      == ["arn:aws:secretsmanager:mx-central-1:123456789012:secret:conexion"]
    )
    error_message = "El despachador puede leer algo más que su conexión a la base."
  }
  assert {
    condition     = length(jsondecode(aws_iam_role_policy.proceso["api"].policy).Statement[0].Resource) == 4
    error_message = "La API lee su conexión, las llaves de los clientes y una por banco: ni más ni menos."
  }
  assert {
    condition = alltrue([
      for r in aws_iam_role_policy.proceso : alltrue([for d in jsondecode(r.policy).Statement : d.Resource != "*" && !strcontains(jsonencode(d.Action), "*")])
    ])
    error_message = "Hay un permiso con comodín."
  }
  assert {
    condition = alltrue([
      for nombre, r in aws_iam_role.proceso :
      jsondecode(r.assume_role_policy).Statement[0].Condition.StringEquals["aws:RequestTag/kubernetes-service-account"] == "acuse-${nombre}"
    ])
    error_message = "Un proceso puede presentarse con la identidad de otro."
  }
}

run "github_publica_solo_desde_main" {
  command = plan

  assert {
    condition = (
      jsondecode(aws_iam_role.publicar.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]
      == "repo:christianescamilla15-cell/acuse:ref:refs/heads/main"
    )
    error_message = "Otra rama, o un PR de cualquiera, podría publicar imágenes."
  }
  assert {
    condition     = aws_ecr_repository.acuse.image_tag_mutability == "IMMUTABLE"
    error_message = "Una etiqueta publicada se puede volver a escribir."
  }
}

run "el_cluster_no_esta_en_internet" {
  command = plan

  assert {
    condition     = !aws_eks_cluster.este.vpc_config[0].endpoint_public_access && aws_eks_cluster.este.vpc_config[0].endpoint_private_access
    error_message = "La puerta de control del clúster se ve desde internet."
  }
  assert {
    condition     = aws_launch_template.nodos.metadata_options[0].http_tokens == "required" && aws_launch_template.nodos.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "Un pod puede tomar las credenciales de su nodo."
  }
  assert {
    condition     = jsondecode(aws_eks_addon.red.configuration_values).enableNetworkPolicy == "true"
    error_message = "Sin esto, las reglas de red de Kubernetes no cierran nada."
  }
  assert {
    condition     = !aws_eks_cluster.este.access_config[0].bootstrap_cluster_creator_admin_permissions
    error_message = "Quien crea el clúster se quedaría con permisos que nadie pidió."
  }
}

run "una_base_callada_tambien_suena" {
  command = plan

  assert {
    condition     = alltrue([for a in aws_cloudwatch_metric_alarm.base : a.treat_missing_data == "breaching"])
    error_message = "Una base que ya no se mide pasaría por sana."
  }
}

run "un_banco_nuevo_es_una_entrada_en_la_lista" {
  command = plan

  variables {
    bancos = {
      banco-norte  = { direcciones = ["203.0.113.10/32"] }
      banco-sur    = { direcciones = ["198.51.100.0/28"] }
      banco-centro = { direcciones = ["192.0.2.0/28", "192.0.2.40/32"] }
    }
    llaves_acuses = {
      banco-norte  = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres"
      banco-sur    = "la-llave-de-prueba-del-sur-de-mas-de-32-caracteres"
      banco-centro = "la-llave-de-prueba-del-centro-de-mas-de-32-caracteres"
    }
  }
  assert {
    condition     = length(aws_route.a_un_banco) == 12 && contains(keys(aws_secretsmanager_secret.llave_acuses), "banco-centro")
    error_message = "Al banco nuevo le falta su camino o su llave."
  }
}

run "una_salida_ancha_no_pasa" {
  command         = plan
  expect_failures = [var.bancos]
  variables {
    bancos = {
      banco-norte = { direcciones = ["0.0.0.0/0"] }
      banco-sur   = { direcciones = ["198.51.100.0/28"] }
    }
  }
}

run "dos_bancos_no_comparten_llave" {
  command         = plan
  expect_failures = [var.llaves_acuses]
  variables {
    llaves_acuses = {
      banco-norte = "la-misma-llave-de-prueba-de-mas-de-32-caracteres"
      banco-sur   = "la-misma-llave-de-prueba-de-mas-de-32-caracteres"
    }
  }
}

run "un_usuario_no_administra" {
  command         = plan
  expect_failures = [var.administradores]
  variables {
    administradores = ["arn:aws:iam::123456789012:user/alguien"]
  }
}

run "con_dos_nodos_no_pasa" {
  command         = plan
  expect_failures = [var.nodos]
  variables {
    nodos = { tipo = "m7i.large", minimo = 2, maximo = 4 }
  }
}
