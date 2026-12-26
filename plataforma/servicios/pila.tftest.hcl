# terraform -chdir=plataforma/servicios test
#
# Lo que esta pila promete, comprobado sin clúster: los proveedores son de mentira y sólo se revisa lo que se pediría.

mock_provider "kubernetes" {}
mock_provider "helm" {}

override_data {
  target = data.kubernetes_resource.servicio_api
  values = { object = { spec = { clusterIP = "10.96.0.1" } } }
}

override_data {
  target = data.kubernetes_resource.puntos_api
  values = { object = { endpoints = [{ addresses = ["192.0.2.10"] }] } }
}

variables {
  kubeconfig    = "no-se-usa"
  contexto      = "no-se-usa"
  version_acuse = "prueba"
  version_banco = "prueba"
  llaves_acuses = {
    banco-norte = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres"
    banco-sur   = "la-llave-de-prueba-del-sur-de-mas-de-32-caracteres"
  }
  llaves_clientes = {
    tienda    = "la-llave-de-prueba-de-la-tienda-de-mas-de-32-caracteres"
    operacion = "la-llave-de-prueba-de-operacion-de-mas-de-32-caracteres"
  }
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

# Una salida sin destino es una salida a cualquier parte. Aquí se nota aunque la regla la agregue alguien después.
run "nadie_sale_a_cualquier_parte" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for reglas in [
        values(kubernetes_network_policy_v1.nombres), values(kubernetes_network_policy_v1.api_kubernetes),
        values(kubernetes_network_policy_v1.crear_base), values(kubernetes_network_policy_v1.base),
        values(kubernetes_network_policy_v1.a_la_base), values(kubernetes_network_policy_v1.despachar),
        values(kubernetes_network_policy_v1.acusar),
        [kubernetes_network_policy_v1.operador, kubernetes_network_policy_v1.observar],
      ] : [for regla in reglas : [for salida in regla.spec[0].egress : length(salida.to) > 0]]
    ]))
    error_message = "Hay una regla de salida que no dice a dónde."
  }

  assert {
    condition = toset(flatten([
      for salida in kubernetes_network_policy_v1.api_kubernetes["acuse"].spec[0].egress :
      [for destino in salida.to : destino.ip_block[0].cidr]
    ])) == toset(["10.96.0.1/32", "192.0.2.10/32"])
    error_message = "De las bases a Kubernetes: su servicio y lo que hay detrás, nada más."
  }
}

# Con esto cerrado, una primaria sana se detenía cuando la API de Kubernetes dejaba de contestar.
run "las_bases_se_pueden_preguntar_si_siguen_ahi" {
  command = plan

  assert {
    condition = alltrue([
      for base in kubernetes_network_policy_v1.base : anytrue([
        for salida in base.spec[0].egress : contains(salida.ports[*].port, "8000")
        ]) && anytrue([
        for entrada in base.spec[0].ingress : contains(entrada.ports[*].port, "8000") && anytrue([
          for origen in entrada.from : try(origen.pod_selector[0].match_labels["cnpg.io/podRole"] == "instance", false)
        ])
      ])
    ])
    error_message = "Las instancias de una base necesitan el puerto 8000 entre ellas, de ida y de vuelta."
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
    llaves_acuses = {
      banco-norte  = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres"
      banco-sur    = "la-llave-de-prueba-del-sur-de-mas-de-32-caracteres"
      banco-centro = "la-llave-de-prueba-del-centro-de-mas-de-32-caracteres"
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
  expect_failures = [var.llaves_acuses]

  variables {
    llaves_acuses = { banco-norte = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres", banco-sur = "corta" }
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

run "un_banco_sin_llave_no_pasa" {
  command         = plan
  expect_failures = [var.llaves_acuses]

  variables {
    llaves_acuses = { banco-norte = "la-llave-de-prueba-del-norte-de-mas-de-32-caracteres" }
  }
}

run "sin_quien_opere_no_pasa" {
  command         = plan
  expect_failures = [var.llaves_clientes]

  variables {
    llaves_clientes = { tienda = "la-llave-de-prueba-de-la-tienda-de-mas-de-32-caracteres" }
  }
}

run "un_cliente_puede_tener_dos_llaves_mientras_cambia" {
  command = plan

  variables {
    llaves_clientes = {
      tienda    = "la-llave-de-prueba-de-la-tienda-de-mas-de-32-caracteres\nla-llave-nueva-de-la-tienda-de-mas-de-32-caracteres\n"
      operacion = "la-llave-de-prueba-de-operacion-de-mas-de-32-caracteres"
    }
  }
}

run "dos_clientes_no_comparten_llave_ni_mientras_cambian" {
  command         = plan
  expect_failures = [var.llaves_clientes]

  variables {
    llaves_clientes = {
      tienda    = "la-llave-de-prueba-de-la-tienda-de-mas-de-32-caracteres\nla-llave-de-prueba-de-operacion-de-mas-de-32-caracteres"
      operacion = "la-llave-de-prueba-de-operacion-de-mas-de-32-caracteres"
    }
  }
}
