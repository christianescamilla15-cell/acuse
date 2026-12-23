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

variable "llave_acuses" {
  description = <<-EOT
    Con esta llave firman los bancos sus acuses. Es efímera: Terraform la entrega al clúster y no la guarda ni en el
    estado ni en el plan. Su dueño es quien la pasa (una bóveda, un secreto del CI), no este repositorio.
  EOT
  type        = string
  sensitive   = true
  ephemeral   = true

  validation {
    condition     = length(var.llave_acuses) >= 32
    error_message = "La llave necesita al menos 32 caracteres."
  }
}

variable "revision_llave" {
  description = "Súbela en uno para rotar la llave. Como el valor no se guarda, es la única señal de que cambió."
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
