# Pila 2 · todo lo que corre dentro del clúster.
terraform {
  required_version = "~> 1.17"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "3.6.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "3.3.0"
    }
  }

  # Estado local: esto se levanta y se tira en una máquina. Con más de una persona aplicando va en un respaldo remoto
  # con candado (S3 con use_lockfile), y eso es lo primero que cambiaría. Ver docs/adr/0010-dos-pilas-y-lo-que-no-cubren.md.
}

provider "kubernetes" {
  config_path    = var.kubeconfig
  config_context = var.contexto
}

provider "helm" {
  kubernetes = {
    config_path    = var.kubeconfig
    config_context = var.contexto
  }
}
