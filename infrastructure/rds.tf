resource "aws_db_subnet_group" "main" {
  name       = "${var.project_name}-db"
  subnet_ids = [for subnet in aws_subnet.private : subnet.id]
}

resource "aws_db_instance" "main" {
  identifier     = "${var.project_name}-db"
  engine         = "postgres"
  engine_version = "17"
  instance_class = "db.t4g.micro"
  db_name        = "gas"
  username       = "gas_admin"
  port           = 5432

  password_wo         = var.rds_password
  password_wo_version = 1

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  publicly_accessible    = false
  multi_az               = false

  backup_retention_period = 1
  skip_final_snapshot     = true

  tags = {
    Name = "${var.project_name}-db"
  }
}

resource "aws_ssm_parameter" "rds_bootstrap" {
  name             = "/${var.project_name}/rds/bootstrap"
  type             = "SecureString"
  tier             = "Standard"
  value_wo         = var.rds_password
  value_wo_version = aws_db_instance.main.password_wo_version
}
