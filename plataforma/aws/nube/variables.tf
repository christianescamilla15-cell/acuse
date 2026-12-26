variable "nombre" {
  description = "Prefijo de todo lo que crea esta pila."
  type        = string
  default     = "acuse"
}

variable "region" {
  description = "Región de AWS. La de México deja los datos en el país."
  type        = string
  default     = "mx-central-1"
}

variable "red" {
  description = "Direcciones de la red privada. Un /16 alcanza para tres zonas con espacio para crecer."
  type        = string
  default     = "10.40.0.0/16"
  validation {
    condition     = can(cidrhost(var.red, 0)) && endswith(var.red, "/16")
    error_message = "La red tiene que ser un /16."
  }
}

variable "bancos" {
  description = "A qué direcciones se le puede hablar a cada banco. Es la única salida que tiene el servicio."
  type        = map(object({ direcciones = set(string) }))
  validation {
    condition = length(var.bancos) > 0 && alltrue(flatten([
      for banco in values(var.bancos) : [
        for d in banco.direcciones : can(cidrhost(d, 0)) && try(tonumber(split("/", d)[1]) >= 24, false)
      ]
    ]))
    error_message = "Cada dirección va con su máscara, de /24 a /32. Una más ancha ya es una salida a cualquier parte."
  }
}

variable "llaves_acuses" {
  description = <<-EOT
    La llave con la que firma sus acuses cada banco, por nombre. Es efímera: se escribe en Secrets Manager y no queda en
    el estado ni en el plan.
  EOT
  type        = map(string)
  sensitive   = true
  ephemeral   = true
  validation {
    condition     = keys(var.llaves_acuses) == keys(var.bancos)
    error_message = "Hace falta una llave por banco, con el mismo nombre que tiene en «bancos»."
  }
  validation {
    condition     = alltrue([for llave in values(var.llaves_acuses) : length(llave) >= 32])
    error_message = "Cada llave necesita al menos 32 caracteres."
  }
  validation {
    condition     = length(distinct(values(var.llaves_acuses))) == length(var.llaves_acuses)
    error_message = "Dos bancos con la misma llave pueden confirmar el uno por el otro."
  }
}

variable "llaves_clientes" {
  description = <<-EOT
    La llave con la que firma sus peticiones cada quien que puede pedir pagos, por nombre, y la de «operacion», que reabre
    y cierra lo apartado. Para cambiar una sin dejar a nadie fuera, van las dos en renglones aparte hasta que el cliente
    use la nueva. Efímeras, como las de los bancos.
  EOT
  type        = map(string)
  sensitive   = true
  ephemeral   = true

  validation {
    condition     = contains(keys(var.llaves_clientes), "operacion") && length(var.llaves_clientes) > 1
    error_message = "Hace falta la llave de «operacion» y la de al menos un cliente."
  }
  validation {
    condition = alltrue(flatten([
      for suyas in values(var.llaves_clientes) : [for llave in split("\n", trimspace(suyas)) : length(llave) >= 32]
    ]))
    error_message = "Cada llave necesita al menos 32 caracteres."
  }
  validation {
    condition = length(distinct(flatten([for suyas in values(var.llaves_clientes) : split("\n", trimspace(suyas))]))) == length(
      flatten([for suyas in values(var.llaves_clientes) : split("\n", trimspace(suyas))])
    )
    error_message = "Hay una llave repetida: quien la tenga podría hacerse pasar por otro."
  }
}

variable "revision_llaves" {
  description = "Súbela en uno para escribir llaves nuevas: como no se guardan, es la única señal de que cambiaron."
  type        = number
  default     = 1
}

variable "revision_clave_bd" {
  description = "Súbela en uno para generar otra contraseña del servicio en la base."
  type        = number
  default     = 1
}

variable "administradores" {
  description = "ARN de los roles que pueden administrar el clúster. Quien lo crea no se queda con permisos por omisión."
  type        = set(string)
  validation {
    condition     = length(var.administradores) > 0 && alltrue([for a in var.administradores : can(regex("^arn:aws:iam::[0-9]{12}:role/", a))])
    error_message = "Hace falta al menos un rol, y tienen que ser roles: un usuario trae llaves que no vencen."
  }
}

variable "repositorio" {
  description = "Repositorio de GitHub que publica las imágenes, como dueño/nombre."
  type        = string
  default     = "christianescamilla15-cell/acuse"
}

variable "correo_avisos" {
  description = "A quién se le avisa cuando algo suena."
  type        = string
}

variable "tope_mensual_usd" {
  description = "Gasto del mes, en dólares, a partir del cual se avisa. Al 80 % de lo real y al 100 % de lo previsto."
  type        = number
  default     = 1100
}

variable "version_kubernetes" {
  description = "La misma versión menor que prueba el laboratorio de fallas."
  type        = string
  default     = "1.36"
}

variable "version_postgres" {
  description = "La misma que prueban el laboratorio y el CI."
  type        = string
  default     = "18.7"
}

variable "clase_bd" {
  description = "Tamaño de la base."
  type        = string
  default     = "db.m7g.large"
}

variable "disco_bd_gb" {
  description = "Disco inicial de la base. Crece solo hasta cinco veces eso."
  type        = number
  default     = 100
}

variable "nodos" {
  description = "Máquinas del clúster: de qué tipo y cuántas, siempre al menos una por zona."
  type        = object({ tipo = string, minimo = number, maximo = number })
  default     = { tipo = "m7i.large", minimo = 3, maximo = 9 }
  validation {
    condition     = var.nodos.minimo >= 3 && var.nodos.maximo >= var.nodos.minimo
    error_message = "Con menos de tres nodos, perder una zona es perder el servicio."
  }
}

variable "desechable" {
  description = "Sólo para ensayos: quita los seguros que impiden borrar la base, los respaldos y las llaves."
  type        = bool
  default     = false
}
