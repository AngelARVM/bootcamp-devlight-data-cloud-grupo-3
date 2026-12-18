# Analítica de gas natural en Argentina

## Índice

- [Integrantes](#integrantes)
- [Qué problema resuelve](#qué-problema-resuelve)
- [Alcance del MVP](#alcance-del-mvp)
- [Datos](#datos)
- [Tech stack](#tech-stack)
- [Repositorio](#repositorio)
- [Carga y ETL en local](#carga-y-etl-en-local)
- [Infraestructura en AWS](#infraestructura-en-aws)
- [Pendiente](#pendiente)

## Integrantes

- Angel Romero
- Federico Fernandez
- Alan Prestia

## Qué problema resuelve

El proyecto ayuda a equipos de planificación del sector gasífero a preparar escenarios de demanda estacional y decidir qué provincias, tipos de cliente o rutas de abastecimiento conviene revisar primero.

El dashboard muestra las entregas mensuales, la variación interanual por provincia, los picos por tipo de cliente y la participación de cada ruta en la recepción de gas. Entre 2021 y 2025, las entregas domiciliarias alcanzaron su pico en julio y las destinadas a centrales eléctricas en enero. Las tres principales rutas concentraron el 84 % de la recepción reportada.

## Alcance del MVP

El MVP cubre el recorrido desde los Excel de ENARGAS hasta un dashboard en AWS.

- Carga repetible de GED, GRT y GEGU en el modelo transaccional.
- ETL al modelo analítico y validación mensual de volúmenes y clientes.
- Restauración de los datos analíticos en PostgreSQL privado en Amazon RDS.
- Dashboard en Metabase para consultar entregas y recepción de gas, desplegado en EC2 con acceso autenticado por HTTPS.

## Datos

Usamos reportes mensuales de ENARGAS y su glosario.

- **GED** — entregas de gas y clientes facturables por provincia, distribuidora y tipo de cliente.
- **GRT** — recepción de gas por origen y gasoducto.
- **GEGU** — entregas a grandes usuarios por provincia y rama de actividad.

Cada reporte se analiza por separado para evitar contar dos veces el mismo volumen.

[Datos operativos de ENARGAS](https://www.enargas.gob.ar/secciones/transporte-y-distribucion/datos-operativos.php)

## Tech stack

| Capa | Tecnologías |
|---|---|
| Carga y ETL | Python, `psycopg` y SQL |
| Bases de datos | PostgreSQL 19 en local y PostgreSQL 17 en Amazon RDS |
| Dashboard | Metabase |
| Contenedores y comandos | Docker, Docker Compose y Make |
| Infraestructura | Terraform y AWS (VPC, EC2, RDS, Elastic IP, IAM y SSM Parameter Store) |
| Acceso web | Caddy para HTTPS y Nginx para las pruebas de salud |
| Versionado | Git y GitHub |

## Repositorio

- `data_pipeline/` — carga de Excel, ETL, esquemas SQL y diagramas.
- `app/` — configuración de Metabase y comandos para restaurar el dump.
- `infrastructure/` — Terraform para desplegar la red, EC2 y RDS en AWS.

## Carga y ETL en local

Colocá los Excel en `data_pipeline/data/` y definí `POSTGRES_PASSWORD` en `data_pipeline/.env`.

Desde la raíz del repositorio:

~~~sh
cd data_pipeline
docker compose up -d --wait db
docker compose run --rm --build loader python load.py --load-transaccional
docker compose run --rm loader python etl.py
make dump-analitica
~~~

`load.py` carga el esquema `transaccional`. `etl.py` genera el esquema `analitica` y compara los totales con el origen. El dump queda en `data_pipeline/data/analitica.sql`.

| Fuente | Filas transaccionales | Filas analíticas |
|---|---:|---:|
| GED | 60.168 | 60.168 |
| GRT | 4.106 | 3.928 |
| GEGU | 65.496 | 65.474 |

La validación mensual confirmó que los volúmenes coinciden en las tres fuentes y que el conteo de clientes coincide en GED.

## Infraestructura en AWS

Terraform define la red, la instancia EC2 y el RDS PostgreSQL privado. Metabase corre en EC2 con Docker Compose y consulta los datos restaurados en RDS. Caddy publica el dashboard por HTTPS.

Desde `infrastructure/`, completá `.env` y `terraform.tfvars` a partir de los ejemplos. Usá tus propias credenciales de AWS con permisos para red, EC2, IAM, RDS y SSM. Definí `TF_VAR_rds_password` en `.env`.

~~~sh
make shell
~~~

Dentro del contenedor:

~~~sh
tf init
tf plan
tf apply
~~~

`/healthz` comprueba que el servicio en EC2 responde. `/healthz/rds` comprueba la conexión con RDS mediante `SELECT 1`.

## Pendiente

- Conciliar el detalle de GEGU con la vista publicada por ENARGAS.
