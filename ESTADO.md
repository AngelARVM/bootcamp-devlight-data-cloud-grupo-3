# Estado del proyecto

El proyecto integra reportes de gas de ENARGAS en PostgreSQL para construir un dashboard. El modelo transaccional registra los datos de origen y el modelo analítico permite consultar las entregas, la recepción y el consumo de grandes usuarios industriales por separado.

## Datos y ETL local

- Se probó la lectura de los siete Excel con una base temporal. El modelo transaccional actual usa GED, GRT y GEGU, con equivalencias y reglas del glosario.
- `load.py` carga los tres reportes completos en el esquema `transaccional`. Registra cada archivo por su hash para evitar cargas duplicadas.
- `etl.py` genera las dimensiones y las tres tablas de hechos en el esquema `analitica`. Usa una versión por fuente y mes.
- Se verificaron la recarga del ETL y la conciliación mensual entre ambos esquemas. El volumen coincide para las tres fuentes y el conteo de clientes coincide para GED.

| Fuente | Filas transaccionales | Filas analíticas |
|---|---:|---:|
| GED | 60.168 | 60.168 |
| GRT | 4.106 | 3.928 |
| GEGU | 65.496 | 65.474 |

### Cómo correrlo

Desde la **raíz del repositorio**, entrá a `data_pipeline/`. Docker Compose usa los Excel de `data_pipeline/data/` y necesita `POSTGRES_PASSWORD` en `data_pipeline/.env`.

```sh
cd data_pipeline

# Cargar GED, GRT y GEGU en PostgreSQL local.
docker compose run --rm --build loader python load.py --load-transaccional

# Generar las tablas analíticas a partir del esquema transaccional.
docker compose run --rm loader python etl.py

# Consultar PostgreSQL local.
make psql

# Exportar el esquema analítico y sus datos.
make dump-analitica
```

El dump se guarda en `data_pipeline/data/analitica.sql`. Se revisaron sus conteos, volúmenes y referencias a dimensiones.

## Infraestructura en AWS

- Terraform desplegó la red, los permisos, una EC2 y un PostgreSQL privado en RDS de una sola zona.
- Se verificó desde internet que la EC2 recibe tráfico HTTP y que el endpoint `/healthz/rds` ejecuta `SELECT 1` en RDS.
- Los datos del pipeline están cargados y validados en PostgreSQL local. La prueba en AWS confirmó la conexión entre EC2 y RDS.

### Cómo correr Terraform

Desde la **raíz del repositorio**, entrá a `infrastructure/` y configurá `infrastructure/.env` con **tus propias credenciales de AWS**. La identidad que uses debe tener las políticas y los permisos que ya se prepararon para el proyecto, incluidos los de red, EC2, IAM, RDS y SSM Parameter Store. El `.env` también debe incluir `TF_VAR_rds_password` para los planes que lo requieran.

```sh
cd infrastructure
make prepare
# Completá .env antes de abrir el contenedor.
make shell
```

Dentro del contenedor:

```sh
terraform init
terraform plan
```

El `.env`, el estado de Terraform y los planes guardados se mantienen fuera del repo público.

## Pendiente

- Probar la restauración de `analitica.sql` en una base vacía y confirmar que los resultados de GEGU coincidan con la vista publicada del Excel.
- Evaluar y elegir la herramienta de BI. Metabase en EC2 es la opción que venimos considerando.
- Una vez elegida la herramienta, integrar su despliegue con `infrastructure/`, cargar el modelo analítico en el RDS de destino y conectar el dashboard.
