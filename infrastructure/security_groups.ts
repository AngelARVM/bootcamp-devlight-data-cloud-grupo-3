resource "aws_security_group" "ec2" {
	name		= "${var.project_name}-ec2"
	description	= "Access for EC2"
	vpc_id		= aws_vpc.main.id
}

resource "aws_security_group" "rds"	{
	name		= "${var.project.name}-rds"
	description	= "Postgresql access form EC2"
	vpc_id		= aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "ec2_http" {
	security_group_id	= aws_security_group.ec2.id
	cidr_ipv4			= var.http_cidr
	ip_protocol			= "tcp"
	from_port			= 80
	to_port				= 80
}

resource "aws_vpc_security_group_egress_rule" "ec2_https" {
	security_group_id	= aws_security_group.ec2.id
	cidr_ipv4			= "0.0.0.0/0"
	ip_protocol			= "tcp"
	from_port			= 443
	to_port				= 443
}

resource "aws_vpc_security_group_egress_rule" "ec2_to_rds" {
	security_group_id				= aws_security_group.ec2.id
	referenced_security_group_id	= aws_security_group.rds.id
	ip_protocol						= "tcp"
	from_port						= 5432
	to_port							= 5432
}

resource "aws_vpc_security_group_ingress_rule" "rds_from_ec2" {
	security_group_id 				= aws_security_group.rds.id
	referenced_security_group_id	= aws_security_group.ec2.id
	ip_protocol						= "tcp"
	from_port						= 5432
	to_port							= 5432
}
