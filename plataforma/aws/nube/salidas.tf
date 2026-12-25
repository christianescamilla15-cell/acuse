output "direcciones_de_salida" {
  description = "Las que cada banco tiene que dejar pasar. No cambian mientras exista la pila."
  value       = sort([for ip in aws_eip.salida : ip.public_ip])
}

output "registro" {
  description = "A dónde se publica la imagen."
  value       = aws_ecr_repository.acuse.repository_url
}

output "rol_publicar" {
  description = "El rol que pide GitHub Actions para publicar."
  value       = aws_iam_role.publicar.arn
}

output "cluster" {
  description = "Para `aws eks update-kubeconfig`, desde adentro de la red."
  value       = aws_eks_cluster.este.name
}

output "secretos" {
  description = "Dónde está cada secreto. Los valores no salen de Secrets Manager."
  value = {
    conexion = aws_secretsmanager_secret.conexion.name
    acuses   = { for banco, s in aws_secretsmanager_secret.llave_acuses : banco => s.name }
  }
}
