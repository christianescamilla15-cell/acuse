# Pila «nube» · lo que Acuse necesita de AWS para dejar de vivir en un clúster de laboratorio.
terraform {
  required_version = "~> 1.17"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.75.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "3.9.1"
    }
  }

  # La cubeta y la región llegan en el `init`. El candado es un archivo junto al estado: dos `apply` a la vez no se pisan.
  backend "s3" {
    key          = "acuse/nube.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { proyecto = var.nombre, pila = "nube", administrado = "terraform" }
  }
}

data "aws_caller_identity" "esta" {}

locals {
  cuenta = data.aws_caller_identity.esta.account_id
}
