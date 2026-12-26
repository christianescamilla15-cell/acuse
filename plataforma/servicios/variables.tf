variable "kubeconfig" {
  description = "Salida `kubeconfig` de la pila «cluster»."
  type        = string
}

variable "contexto" {
  description = "Salida `contexto` de la pila «cluster»."
  type        = string
}

variable "version_acuse" {
  description = "Etiqueta de la imagen `acuse` (el producto)."
  type        = string
}

variable "version_banco" {
  description = "Etiqueta de la imagen `acuse-banco` (los bancos simulados)."
  type        = string
}

variable "llaves_acuses" {
  description = <<-EOT
    La llave con la que firma sus acuses cada banco, por nombre. Son efímeras: Terraform las entrega al clúster y no las
    guarda ni en el estado ni en el plan. Su dueño es quien las pasa (una bóveda, un secreto del CI), no este
    repositorio.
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
  description = "Súbela en uno para rotar llaves. Como los valores no se guardan, es la única señal de que cambiaron."
  type        = number
  default     = 1
}

variable "bancos" {
  description = "Los receptores: a qué destino atiende cada uno y cuánto se espera su acuse antes de volver a mandar."
  type = map(object({
    destino       = string
    plazo_acuse_s = number
  }))
  default = {
    banco-norte = { destino = "NORTE", plazo_acuse_s = 10 }
    banco-sur   = { destino = "SUR", plazo_acuse_s = 10 }
  }
}

variable "arriendo_s" {
  description = "Segundos que una entrega es de quien la tomó. Si no alcanza para el peor caso, el proceso no arranca."
  type        = number
  default     = 20
}

variable "espera_despliegue_s" {
  description = "Cuánto se espera a que una versión nueva quede sana antes de regresar a la anterior."
  type        = number
  default     = 300
}
