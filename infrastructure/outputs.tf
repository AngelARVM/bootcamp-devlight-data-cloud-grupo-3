output "ec2_instance_id" {
	description	= "ID de la EC2 para usar con system manager"
	value		= aws_instance.app.id
}

output "ec2_health_url" {
	description	= "URL del endpoint http de prueba"
	value		= "http://${aws_instance.app.public_ip}/healthz"
}

output "rds_host" {
  description = "Nombre DNS privado de RDS, sin el puerto."
  value       = aws_db_instance.main.address
}

output "ec2_rds_health_url" {
  value = "http://${aws_instance.app.public_ip}/healthz/rds"
}
