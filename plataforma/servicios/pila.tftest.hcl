# terraform -chdir=plataforma/servicios test
#
# Lo que esta pila promete, comprobado sin clúster: los proveedores son de mentira y sólo se revisa lo que se pediría.

mock_provider "kubernetes" {}
mock_provider "helm" {}

variables {
  kubeconfig    = "no-se-usa"
  contexto      = "no-se-usa"
  version_acuse = "prueba"
  version_banco = "prueba"
  llave_acuses  = "una-llave-de-prueba-de-mas-de-32-caracteres"
}

run "todo_empieza_cerrado" {
  command = plan

  assert {
    condition = alltrue([
      for espacio, regla in kubernetes_network_policy_v1.nada :
      length(regla.spec[0].policy_types) == 2 && length(regla.spec[0].ingress) == 0 && length(regla.spec[0].egress) == 0
    ])
    error_message = "La regla base de cada espacio debe cerrar entrada y salida, sin excepciones."
  }

  assert {
    condition     = keys(kubernetes_network_policy_v1.nada) == keys(kubernetes_namespace_v1.espacio)
    error_message = "Hay un espacio sin su regla base: ahí todo quedaría abierto."
  }

  assert {
    condition = alltrue([
      for espacio in kubernetes_namespace_v1.espacio :
      espacio.metadata[0].labels["pod-security.kubernetes.io/enforce"] == "restricted"
    ])
    error_message = "Todos los espacios exigen el nivel «restricted»."
  }
}

run "un_banco_nuevo_es_una_entrada_en_la_lista" {
  command = plan

  variables {
    bancos = {
      banco-norte  = { destino = "NORTE", plazo_acuse_s = 10 }
      banco-sur    = { destino = "SUR", plazo_acuse_s = 10 }
      banco-centro = { destino = "CENTRO", plazo_acuse_s = 45 }
    }
  }

  assert {
    condition = alltrue([
      contains(keys(kubernetes_namespace_v1.espacio), "banco-centro"),
      contains(keys(helm_release.base_banco), "banco-centro"),
      contains(keys(helm_release.banco), "banco-centro"),
      contains(keys(kubernetes_network_policy_v1.despachar), "banco-centro"),
      contains(keys(kubernetes_network_policy_v1.recibir), "banco-centro"),
      contains(keys(kubernetes_network_policy_v1.acusar), "banco-centro"),
      contains(keys(kubernetes_secret_v1.llave_acuses), "banco-centro"),
    ])
    error_message = "Al banco nuevo le falta su espacio, su base, su red o su llave."
  }

  assert {
    condition     = yamldecode(helm_release.acuse.values[0]).rutas.canales["banco-centro"].plazo_acuse_s == 45
    error_message = "Acuse no supo del banco nuevo."
  }

  assert {
    condition = [
      for regla in yamldecode(helm_release.acuse.values[0]).rutas.reglas : regla.cuando.destino if regla.canal == "banco-centro"
    ] == ["CENTRO"]
    error_message = "Falta la regla que le manda lo suyo al banco nuevo."
  }
}

run "la_base_no_acepta_con_una_sola_copia" {
  command = plan

  assert {
    condition = (
      yamldecode(helm_release.base_acuse.values[0]).instancias == 3
      && yamldecode(helm_release.base_acuse.values[0]).sincronas >= 1
    )
    error_message = "Un «aceptado» tiene que estar escrito en más de un nodo."
  }

  assert {
    condition     = helm_release.acuse.atomic
    error_message = "Una versión que no queda sana tiene que regresar sola a la anterior."
  }
}

run "una_llave_corta_no_pasa" {
  command         = plan
  expect_failures = [var.llave_acuses]

  variables {
    llave_acuses = "corta"
  }
}
