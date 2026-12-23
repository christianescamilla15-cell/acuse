output "direcciones" {
  description = "Desde esta máquina (los puertos los publica la pila «cluster»)."
  value = {
    acuse      = "http://localhost:30080"
    prometheus = "http://localhost:30090"
    grafana    = "http://localhost:30030/d/acuse"
  }
}
