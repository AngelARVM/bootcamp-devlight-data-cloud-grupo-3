data "aws_ssm_parameter" "al2023" {
  name            = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
  with_decryption = false
}

resource "aws_instance" "app" {
  ami                         = data.aws_ssm_parameter.al2023.insecure_value
  instance_type               = "t3.small"
  subnet_id                   = aws_subnet.public.id
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.ec2.id]
  iam_instance_profile        = aws_iam_instance_profile.ec2.name

  user_data = templatefile("${path.module}/scripts/bootstrap-ec2.sh", {
    aws_region             = var.aws_region
    rds_host               = aws_db_instance.main.address
    rds_port               = aws_db_instance.main.port
    rds_database           = aws_db_instance.main.db_name
    rds_admin              = aws_db_instance.main.username
    rds_password_parameter = aws_ssm_parameter.rds_bootstrap.name
    install_rds_health     = file("${path.module}/scripts/enable-rds-health.sh")
  })
  
  user_data_replace_on_change = true

  credit_specification {
    cpu_credits = "standard"
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = "${var.project_name}-ec2"
  }

  depends_on = [
    aws_route.internet,
    aws_route_table_association.public,
    aws_vpc_security_group_egress_rule.ec2_https,
    aws_iam_role_policy_attachment.ec2_ssm,
    aws_vpc_security_group_egress_rule.ec2_to_rds,
    aws_vpc_security_group_ingress_rule.rds_from_ec2,
  ]
}

resource "aws_eip" "app" {
  domain   = "vpc"
  instance = aws_instance.app.id

  tags = {
    Name = "${var.project_name}-ec2"
  }
}

resource "aws_vpc_security_group_ingress_rule" "ec2_https" {
  security_group_id = aws_security_group.ec2.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

output "metabase_url" {
  value = "https://gas.${aws_eip.app.public_ip}.sslip.io"
}
