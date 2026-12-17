"""Carga el modelo analítico desde el esquema transaccional de PostgreSQL."""

from pathlib import Path

import psycopg
from psycopg import sql


SCHEMA_FILE = Path(__file__).resolve().parent / "schemas" / "analytical_schema.sql"

LOAD_DIMENSIONS = """
INSERT INTO analitica.dim_mes (inicio_mes)
SELECT mes FROM transaccional.entrega_mensual
UNION
SELECT mes FROM transaccional.recepcion_reportada
UNION
SELECT mes FROM transaccional.entrega_industrial_reportada
ON CONFLICT (inicio_mes) DO NOTHING;

INSERT INTO analitica.dim_provincia (nombre)
SELECT nombre FROM transaccional.provincia
ON CONFLICT (nombre) DO NOTHING;

INSERT INTO analitica.dim_distribuidora (nombre_canonico)
SELECT nombre_canonico FROM transaccional.distribuidora
ON CONFLICT (nombre_canonico) DO NOTHING;

INSERT INTO analitica.dim_tipo_cliente (nombre, definicion)
SELECT nombre, definicion FROM transaccional.tipo_cliente
ON CONFLICT (nombre) DO UPDATE SET definicion = EXCLUDED.definicion;

INSERT INTO analitica.dim_serie_recepcion (
    grupo_receptor, origen_reportado, gasoducto_reportado
)
SELECT grupo_receptor, origen_reportado, gasoducto_reportado
FROM transaccional.serie_recepcion
ON CONFLICT (grupo_receptor, origen_reportado, gasoducto_reportado) DO NOTHING;

INSERT INTO analitica.dim_rama_actividad (nombre, clasificacion, referencia_ciiu)
SELECT
    rama.nombre,
    string_agg(DISTINCT regla.clasificacion, ', ' ORDER BY regla.clasificacion),
    string_agg(DISTINCT regla.regla, ' | ' ORDER BY regla.regla)
FROM transaccional.rama_actividad AS rama
LEFT JOIN transaccional.regla_ciiu AS regla USING (rama_id)
GROUP BY rama.nombre
ON CONFLICT (nombre) DO UPDATE SET
    clasificacion = EXCLUDED.clasificacion,
    referencia_ciiu = EXCLUDED.referencia_ciiu;
"""

LOAD_GED = """
INSERT INTO analitica.fact_entrega_gas (
    mes_key, provincia_key, distribuidora_key, tipo_cliente_key,
    volumen_miles_m3, clientes_facturables
)
SELECT
    mes.mes_key,
    provincia.provincia_key,
    distribuidora.distribuidora_key,
    cliente.tipo_cliente_key,
    origen.volumen_miles_m3,
    origen.clientes_facturables
FROM origen
JOIN analitica.dim_mes AS mes ON mes.inicio_mes = origen.mes
JOIN transaccional.zona_distribucion AS zona USING (zona_id)
JOIN transaccional.provincia AS provincia_src USING (provincia_id)
JOIN transaccional.distribuidora AS distribuidora_src USING (distribuidora_id)
JOIN transaccional.tipo_cliente AS cliente_src USING (tipo_cliente_id)
JOIN analitica.dim_provincia AS provincia
    ON provincia.nombre = provincia_src.nombre
JOIN analitica.dim_distribuidora AS distribuidora
    ON distribuidora.nombre_canonico = distribuidora_src.nombre_canonico
JOIN analitica.dim_tipo_cliente AS cliente
    ON cliente.nombre = cliente_src.nombre
"""

LOAD_GRT = """
INSERT INTO analitica.fact_recepcion_gas (mes_key, serie_key, volumen_miles_m3)
SELECT mes.mes_key, serie.serie_key, sum(origen.volumen_miles_m3)
FROM origen
JOIN analitica.dim_mes AS mes ON mes.inicio_mes = origen.mes
JOIN transaccional.serie_recepcion AS serie_src USING (serie_id)
JOIN analitica.dim_serie_recepcion AS serie
    ON serie.grupo_receptor = serie_src.grupo_receptor
   AND serie.origen_reportado = serie_src.origen_reportado
   AND serie.gasoducto_reportado = serie_src.gasoducto_reportado
GROUP BY mes.mes_key, serie.serie_key
"""

LOAD_GEGU = """
INSERT INTO analitica.fact_entrega_industrial (
    mes_key, provincia_key, distribuidora_key, rama_key, volumen_miles_m3
)
SELECT
    mes.mes_key,
    provincia.provincia_key,
    distribuidora.distribuidora_key,
    rama.rama_key,
    sum(origen.volumen_miles_m3)
FROM origen
JOIN analitica.dim_mes AS mes ON mes.inicio_mes = origen.mes
JOIN transaccional.zona_distribucion AS zona USING (zona_id)
JOIN transaccional.provincia AS provincia_src USING (provincia_id)
JOIN transaccional.distribuidora AS distribuidora_src USING (distribuidora_id)
JOIN transaccional.rama_actividad AS rama_src USING (rama_id)
JOIN analitica.dim_provincia AS provincia
    ON provincia.nombre = provincia_src.nombre
JOIN analitica.dim_distribuidora AS distribuidora
    ON distribuidora.nombre_canonico = distribuidora_src.nombre_canonico
JOIN analitica.dim_rama_actividad AS rama ON rama.nombre = rama_src.nombre
GROUP BY mes.mes_key, provincia.provincia_key, distribuidora.distribuidora_key, rama.rama_key
"""

FACT_LOADS = (
    ("GED", "entrega_mensual", "fact_entrega_gas", LOAD_GED),
    ("GRT", "recepcion_reportada", "fact_recepcion_gas", LOAD_GRT),
    ("GEGU", "entrega_industrial_reportada", "fact_entrega_industrial", LOAD_GEGU),
)


def refresh_fact(conn, dataset, source_table, fact_table, insert_sql):
    source = sql.Identifier("transaccional", source_table)
    target = sql.Identifier("analitica", fact_table)

    conn.execute(sql.SQL("DELETE FROM {}").format(target))

    statement = sql.SQL("""
        WITH reporte_vigente AS (
            SELECT DISTINCT ON (f.mes) f.mes, f.reporte_id
            FROM {source} AS f
            JOIN transaccional.reporte_importado AS r USING (reporte_id)
            WHERE r.conjunto_origen = %s
            ORDER BY f.mes, r.importado_en DESC, r.reporte_id DESC
        ),
        origen AS (
            SELECT f.*
            FROM {source} AS f
            JOIN reporte_vigente USING (mes, reporte_id)
        ),
        cargadas AS (
            {insert}
            RETURNING volumen_miles_m3
        )
        SELECT
            count(*),
            count(*) FILTER (WHERE volumen_miles_m3 IS NULL),
            sum(volumen_miles_m3),
            (SELECT sum(volumen_miles_m3) FROM origen)
        FROM cargadas
    """).format(source=source, insert=sql.SQL(insert_sql))

    count, nulls, loaded_total, source_total = conn.execute(statement, (dataset,)).fetchone()

    if count == 0:
        raise ValueError(f"{dataset}: la carga de {fact_table} quedó vacía")
    if loaded_total != source_total:
        raise ValueError(
            f"{dataset}: el volumen cargado ({loaded_total}) "
            f"no coincide con el de origen ({source_total})"
        )

    return f"{dataset}: {count} filas, {nulls} volúmenes NULL, total {loaded_total}"


def main():
    try:
        schema = SCHEMA_FILE.read_text(encoding="utf-8")
        with psycopg.connect(connect_timeout=5) as conn:
            # Mismo bloqueo que load.py para evitar que cambie el origen durante el ETL.
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('carga.transaccional'))")
            conn.execute(schema)
            conn.execute(LOAD_DIMENSIONS)
            results = [refresh_fact(conn, *fact_load) for fact_load in FACT_LOADS]
    except (OSError, ValueError, psycopg.Error) as error:
        raise SystemExit(f"Falló el ETL: {error}") from error

    for result in results:
        print(result)


if __name__ == "__main__":
    main()
