variable "aws_region" {
  description = "Región de AWS para el laboratorio."
  type        = string
  default     = "us-east-2"
}

variable "project_name" {
  description = "Prefijo de los nombres de los recursos."
  type        = string
  default     = "gas-tp"
}

variable "vpc_cidr" {
  description = "Bloque IPv4 de la VPC. Cada subred agrega cuatro bits al prefijo."
  type        = string
  default     = "10.40.0.0/16"

  validation {
    condition = (
      can(cidrnetmask(var.vpc_cidr)) &&
      try(tonumber(split("/", var.vpc_cidr)[1]) >= 16 && tonumber(split("/", var.vpc_cidr)[1]) <= 24, false)
    )
    error_message = "Indicá un CIDR IPv4 con prefijo entre /16 y /24 para que las subredes sean válidas en AWS."
  }
}

variable "http_cidr" {
  description = "IPv4 pública autorizada para la prueba HTTP, con sufijo /32."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.http_cidr)) && endswith(var.http_cidr, "/32")
    error_message = "Indicá una IPv4 válida con sufijo /32."
  }
}

variable "rds_password" {
  description = "Contraseña de gas_admin para la instancia de prueba."
  type        = string
  sensitive   = true
  ephemeral   = true
}
