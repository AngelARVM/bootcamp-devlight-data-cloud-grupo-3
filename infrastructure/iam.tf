data "aws_partition" "current" {}

resource "aws_iam_role" "ec2" {
	name	= "${var.project_name}-ec2"

	assume_role_policy	= jsonencode({
		Version		= "2012-10-17"
		Statement	= [{
			Effect		= "Allow"
			Principal 	= { Service = "ec2.amazonaws.com" }
			Action		= "sts:AssumeRole"
		}]
	})
}

resource "aws_iam_role_policy_attachment" "ec2_ssm"	{
	role		= aws_iam_role.ec2.name
	policy_arn	= "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"	
}

resource "aws_iam_instance_profile" "ec2" {
	name	= "${var.project_name}-ec2"
	role	= aws_iam_role.ec2.name
}
