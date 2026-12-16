variable "aws_region" {
	description = "Region AWS"
	type        = string
	default     = "us-east-2"
}

variable "project_name" {
	description = "Prefix"
	type 		= string
	default 	= "gas-tp"
}

variable "vpc_cidr" {
	description = "IPv4 range"
	type 		= string
	default		= "10.40.0.0/16"
}

variable "http_cidr" {
	description	= "IPv4 publica autorizada"
	type		= string

	validation {
		condition	= can(cidrnetmask(var.http_cidr)) && endswith(var.http_cidr, "/32")
		error_message		= "Indica ipv4 con sufijo /32"
	}
}
