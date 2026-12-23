# Pila 1 · el clúster. Aparte de lo que corre dentro porque tiene otra vida: se crea una vez y se toca poco, mientras
# que la pila «servicios» cambia con cada versión. Y porque un proveedor no se puede configurar con algo que el mismo
# `apply` todavía no ha creado: la segunda pila necesita que este clúster ya exista.
terraform {
  required_version = "~> 1.17"

  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "0.13.0"
    }
  }
}

provider "kind" {}

variable "nombre" {
  description = "Nombre del clúster."
  type        = string
  default     = "acuse"
}

variable "imagenes" {
  description = "Imágenes construidas en esta máquina que hay que llevar a los nodos (ya deben existir en Docker)."
  type        = set(string)
  default     = []
}

variable "puertos" {
  description = "Puertos del nodo que se publican en esta máquina: la entrada del servicio y los dos tableros."
  type        = map(number)
  default = {
    acuse      = 30080
    prometheus = 30090
    grafana    = 30030
  }
}

resource "kind_cluster" "este" {
  name           = var.nombre
  node_image     = "kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed"
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    node {
      role = "control-plane"
      dynamic "extra_port_mappings" {
        for_each = var.puertos
        content {
          container_port = extra_port_mappings.value
          host_port      = extra_port_mappings.value
          listen_address = "127.0.0.1"
        }
      }
    }

    # Tres nodos de trabajo: uno por instancia de PostgreSQL, y se puede vaciar uno sin quedarse sin réplica síncrona.
    dynamic "node" {
      for_each = range(3)
      content {
        role = "worker"
      }
    }
  }
}

resource "kind_load" "imagen" {
  for_each     = var.imagenes
  image        = each.value
  cluster_name = kind_cluster.este.name
}

output "kubeconfig" {
  description = "Ruta que usa la pila «servicios»."
  value       = kind_cluster.este.kubeconfig_path
}

output "contexto" {
  value = kind_cluster.este.context_name
}
