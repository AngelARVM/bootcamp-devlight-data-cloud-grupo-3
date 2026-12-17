# Analítica de gas natural en Argentina

## Integrantes

- Angel Romero
- Federico Fernandez
- Alan Prestia

## Qué problema resuelve

El proyecto ayuda a los equipos de planificación del sector gasífero a preparar escenarios de demanda estacional y decidir qué zonas, segmentos o rutas de abastecimiento conviene revisar primero.

Integramos los reportes mensuales de ENARGAS para comparar las entregas por provincia y tipo de cliente, seguir el gas recibido por origen y gasoducto, y ver cómo cambian las entregas a grandes usuarios por rama industrial. Cada proceso se analiza por separado para evitar contar dos veces el mismo volumen.

## Datos

- **GED** — gas entregado por distribuidoras y clientes en condiciones de ser facturados.
- **GRT** — gas recibido por origen y gasoducto.
- **GEGU** — gas entregado a grandes usuarios por provincia y rama de actividad.
- **Glosario** — definiciones, equivalencias de distribuidoras y reglas CIIU.

[Datos operativos de transporte y distribución de ENARGAS](https://www.enargas.gob.ar/secciones/transporte-y-distribucion/datos-operativos.php)

## Repositorio

- `data_pipeline/` — carga de Excel, ETL, esquemas PostgreSQL y diagramas.
- `infrastructure/` — Terraform para desplegar la red, EC2 y RDS en AWS.
- [`ESTADO.md`](ESTADO.md) — avance y tareas pendientes.

## Carga y ETL en local

Necesitás Docker con Compose y los Excel en `data_pipeline/data/`. Creá `data_pipeline/.env` con una contraseña para el PostgreSQL local:

```dotenv
POSTGRES_PASSWORD=tu_contrasena_local
```

Desde la raíz del repositorio:

```sh
cd data_pipeline
docker compose config --quiet
docker compose up -d --wait db
```

### Probar el cargador

Esto lee tres registros de cada uno de los siete Excel, los guarda en una base temporal, los consulta y elimina esa base al terminar.

```sh
docker compose run --rm --build loader python load.py
```

La prueba debe verificar **21 registros**. Para la carga transaccional completa se usan GED, GRT y GEGU.

### Cargar el modelo transaccional

```sh
docker compose run --rm --build loader python load.py --load-transaccional
```

El script crea el esquema `transaccional`, carga los reportes y registra el hash de cada Excel. Si repetís el comando con los mismos archivos, cada reporte debe indicar `este archivo ya se cargó.`

### Generar el modelo analítico

```sh
docker compose run --rm loader python etl.py
```

El ETL toma la versión más reciente de cada fuente para cada mes y carga las dimensiones y los hechos de `analitica`. Compara los volúmenes de origen y destino antes de confirmar la transacción. Ejecutarlo de nuevo debe dar los mismos resultados con los mismos archivos.

### Consultar y validar los datos

Desde `data_pipeline/`:

```sh
make psql
```

Dentro de `psql`:

```sql
\dt transaccional.*
\dt analitica.*

SELECT 'GED' AS fuente, count(*) AS filas, sum(volumen_miles_m3) AS volumen
FROM analitica.fact_entrega_gas
UNION ALL
SELECT 'GRT', count(*), sum(volumen_miles_m3)
FROM analitica.fact_recepcion_gas
UNION ALL
SELECT 'GEGU', count(*), sum(volumen_miles_m3)
FROM analitica.fact_entrega_industrial;
```

| Fuente | Filas transaccionales | Filas analíticas | Volumen de control |
|---|---:|---:|---:|
| GED | 60.168 | 60.168 | `948026969.3389636735577283492` |
| GRT | 4.106 | 3.928 | `1348452268` |
| GEGU | 65.496 | 65.474 | `250159851` |

GRT conserva **581 volúmenes `NULL`** en el modelo analítico. En el caso de GEGU, ya se comprobó la correspondencia con las filas cargadas. Queda pendiente conciliar los resultados con la vista publicada del Excel.

### Exportar y probar el dump

Desde `data_pipeline/`, exportá la estructura y los datos de `analitica`:

```sh
make dump-analitica
```

El archivo queda en `data_pipeline/data/analitica.sql`. Para probar la restauración local en una base nueva:

```sh
(
  set -eu
  restore_db="prueba_analitica_$$"

  docker compose exec -T db sh -c \
    'exec createdb -U "$POSTGRES_USER" -T template0 "$1"' sh "$restore_db"

  trap 'docker compose exec -T db sh -c \
    "exec dropdb -U \"\$POSTGRES_USER\" \"\$1\"" sh "$restore_db"' EXIT

  docker compose exec -T db sh -c \
    'exec psql -X -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$1"' \
    sh "$restore_db" < data/analitica.sql

  docker compose exec -T db sh -c \
    'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' \
    sh "$restore_db" <<'SQL'
SELECT 'GED' AS fuente, count(*) FROM analitica.fact_entrega_gas
UNION ALL
SELECT 'GRT', count(*) FROM analitica.fact_recepcion_gas
UNION ALL
SELECT 'GEGU', count(*) FROM analitica.fact_entrega_industrial;
SQL
)
```

La prueba debe devolver **60.168**, **3.928** y **65.474** filas. La base temporal se elimina al terminar. Para llevar el dump a AWS, queda probar la restauración con la versión de PostgreSQL del RDS de destino. El entorno local usa PostgreSQL 19 y el RDS actual usa PostgreSQL 17.

## Infraestructura en AWS

Terraform crea la VPC, las subredes, los grupos de seguridad, una EC2 y un RDS PostgreSQL privado de una sola zona. Al arrancar, la EC2 publica `/healthz` y configura `/healthz/rds` para probar la conexión con RDS.

### Credenciales y variables

Desde la raíz del repositorio:

```sh
cd infrastructure
make prepare
test -f terraform.tfvars || cp terraform.tfvars.example terraform.tfvars
```

En `infrastructure/.env`, usá las credenciales de tu propio usuario o rol de AWS. Definí `AWS_SESSION_TOKEN` si las credenciales son temporales.

```dotenv
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_SESSION_TOKEN=
AWS_REGION=us-east-2
AWS_DEFAULT_REGION=us-east-2
TF_VAR_rds_password=
```

`TF_VAR_rds_password` es la contraseña de `gas_admin` en RDS. Para trabajar sobre un RDS existente, usá su contraseña actual. Para un despliegue nuevo, elegí una propia.

En `infrastructure/terraform.tfvars`:

```hcl
aws_region   = "us-east-2"
project_name = "gas-tp"
vpc_cidr     = "10.40.0.0/16"
http_cidr    = "203.0.113.10/32"
```

Reemplazá la IP de ejemplo en `http_cidr` por tu IPv4 pública con `/32`. Podés consultarla con:

```sh
curl -4 -fsS https://checkip.amazonaws.com
```

Mantené fuera del repo público los `.env`, los `terraform.tfvars` locales, los `*.tfstate*` y los `*.tfplan`. El archivo `terraform.tfvars.example` sirve de plantilla.

### Políticas del usuario de Terraform

En **IAM → Policies → Create policy → JSON**, creá las dos políticas de abajo y asignálas al usuario o rol con el que vas a correr Terraform. Reemplazá `ACCOUNT_ID` por el ID de tu cuenta. Si cambiás `aws_region` o `project_name`, ajustá también `us-east-2` y `gas-tp` en los ARN y condiciones.

Estas políticas cubren el despliegue actual. Terraform asigna `AmazonSSMManagedInstanceCore` al **rol de la EC2** para que la instancia use Systems Manager durante el arranque.

<details>
<summary>Política gas-tp-terraform-deployer</summary>

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:Describe*",
        "ec2:CreateVpc", "ec2:ModifyVpcAttribute", "ec2:DeleteVpc",
        "ec2:CreateSubnet", "ec2:ModifySubnetAttribute", "ec2:DeleteSubnet",
        "ec2:CreateInternetGateway", "ec2:AttachInternetGateway",
        "ec2:DetachInternetGateway", "ec2:DeleteInternetGateway",
        "ec2:CreateRouteTable", "ec2:AssociateRouteTable",
        "ec2:DisassociateRouteTable", "ec2:ReplaceRouteTableAssociation",
        "ec2:DeleteRouteTable", "ec2:CreateRoute", "ec2:ReplaceRoute", "ec2:DeleteRoute",
        "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup",
        "ec2:AuthorizeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
        "ec2:RevokeSecurityGroupIngress", "ec2:RevokeSecurityGroupEgress",
        "ec2:ModifySecurityGroupRules", "ec2:CreateTags", "ec2:DeleteTags",
        "ec2:RunInstances"
      ],
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-2"}}
    },
    {
      "Effect": "Allow",
      "Action": [
        "ec2:StartInstances", "ec2:StopInstances", "ec2:TerminateInstances",
        "ec2:ModifyInstanceAttribute", "ec2:ModifyInstanceCreditSpecification",
        "ec2:ModifyInstanceMetadataOptions", "ec2:AssociateIamInstanceProfile",
        "ec2:DisassociateIamInstanceProfile", "ec2:ReplaceIamInstanceProfileAssociation"
      ],
      "Resource": "arn:aws:ec2:us-east-2:ACCOUNT_ID:instance/*",
      "Condition": {"StringEquals": {"ec2:ResourceTag/Name": "gas-tp-ec2"}}
    },
    {
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole", "iam:GetRole", "iam:DeleteRole", "iam:UpdateAssumeRolePolicy",
        "iam:ListAttachedRolePolicies", "iam:ListRolePolicies",
        "iam:ListInstanceProfilesForRole", "iam:TagRole", "iam:UntagRole"
      ],
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/gas-tp-ec2"
    },
    {
      "Effect": "Allow",
      "Action": [
        "iam:CreateInstanceProfile", "iam:GetInstanceProfile", "iam:DeleteInstanceProfile",
        "iam:AddRoleToInstanceProfile", "iam:RemoveRoleFromInstanceProfile",
        "iam:TagInstanceProfile", "iam:UntagInstanceProfile"
      ],
      "Resource": "arn:aws:iam::ACCOUNT_ID:instance-profile/gas-tp-ec2"
    },
    {
      "Effect": "Allow",
      "Action": ["iam:AttachRolePolicy", "iam:DetachRolePolicy"],
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/gas-tp-ec2",
      "Condition": {
        "ArnEquals": {
          "iam:PolicyARN": "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
        }
      }
    },
    {
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/gas-tp-ec2",
      "Condition": {"StringEquals": {"iam:PassedToService": "ec2.amazonaws.com"}}
    },
    {
      "Effect": "Allow",
      "Action": "iam:CreateServiceLinkedRole",
      "Resource": "arn:aws:iam::ACCOUNT_ID:role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS",
      "Condition": {"StringEquals": {"iam:AWSServiceName": "rds.amazonaws.com"}}
    },
    {
      "Effect": "Allow",
      "Action": "rds:Describe*",
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-2"}}
    },
    {
      "Effect": "Allow",
      "Action": [
        "rds:CreateDBInstance", "rds:ModifyDBInstance", "rds:DeleteDBInstance",
        "rds:StartDBInstance", "rds:StopDBInstance",
        "rds:CreateDBSubnetGroup", "rds:ModifyDBSubnetGroup", "rds:DeleteDBSubnetGroup",
        "rds:CreateDBSnapshot", "rds:DeleteDBSnapshot",
        "rds:AddTagsToResource", "rds:RemoveTagsFromResource", "rds:ListTagsForResource"
      ],
      "Resource": [
        "arn:aws:rds:us-east-2:ACCOUNT_ID:db:gas-tp-*",
        "arn:aws:rds:us-east-2:ACCOUNT_ID:subgrp:gas-tp-*",
        "arn:aws:rds:us-east-2:ACCOUNT_ID:snapshot:gas-tp-*",
        "arn:aws:rds:us-east-2:ACCOUNT_ID:pg:default.*",
        "arn:aws:rds:us-east-2:ACCOUNT_ID:og:default:*"
      ]
    }
  ]
}
```

</details>

<details>
<summary>Política gas-tp-rds-bootstrap</summary>

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ssm:GetParameter",
      "Resource": "arn:aws:ssm:us-east-2::parameter/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
    },
    {
      "Effect": "Allow",
      "Action": [
        "ssm:PutParameter", "ssm:GetParameter", "ssm:DeleteParameter",
        "ssm:ListTagsForResource", "ssm:AddTagsToResource", "ssm:RemoveTagsFromResource"
      ],
      "Resource": "arn:aws:ssm:us-east-2:ACCOUNT_ID:parameter/gas-tp/rds/bootstrap"
    },
    {
      "Effect": "Allow",
      "Action": "ssm:DescribeParameters",
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-2"}}
    }
  ]
}
```

</details>

### Desplegar

Desde `infrastructure/`:

```sh
make shell
```

Dentro del contenedor:

```sh
tf init
tf validate
tf plan -out=infra.tfplan
```

Revisá la cuenta de AWS que muestra `aws_identity` y los recursos del plan. Cuando coincidan con lo que querés desplegar:

```sh
tf apply infra.tfplan
tf output
```

Si corregís permisos o configuración después de un `apply` fallido, generá un plan nuevo. Terraform puede haber completado parte del anterior.

### Probar EC2 y RDS

Dentro del contenedor de Terraform, obtené las dos URLs:

```sh
tf output -raw ec2_health_url; printf '\n'
tf output -raw ec2_rds_health_url; printf '\n'
```

Desde tu máquina, probalas con la IP pública que muestra el output:

```sh
curl -i --connect-timeout 5 http://IP_PUBLICA_EC2/healthz
curl -i --connect-timeout 5 http://IP_PUBLICA_EC2/healthz/rds
```

- **`/healthz`** debe devolver `200 OK` con `gas-tp-ok`. Verifica el acceso a Nginx en la EC2.
- **`/healthz/rds`** debe devolver `200 OK` con `{"status":"ok","rds":1}`. Verifica que la EC2 se conecta al RDS privado y ejecuta `SELECT 1`.

El primer arranque probado tardó unos **10 minutos**. Si los endpoints siguen fallando después del arranque, revisá el registro de la EC2 desde AWS. El identificador se obtiene con `tf output -raw ec2_instance_id`.

## Pendiente

- Validar la restauración del dump en el PostgreSQL de destino y conciliar GEGU con la vista publicada.
- Elegir la herramienta de BI. Metabase en EC2 es la opción que estamos evaluando.
- Cargar la analítica en RDS e integrar el despliegue de BI con `infrastructure/`.
