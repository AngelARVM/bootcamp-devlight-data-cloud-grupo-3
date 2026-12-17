CREATE SCHEMA IF NOT EXISTS analitica;

CREATE TABLE IF NOT EXISTS analitica.dim_mes (
    inicio_mes date NOT NULL UNIQUE CHECK (extract(day FROM inicio_mes) = 1),
    mes_key integer GENERATED ALWAYS AS (
        extract(year FROM inicio_mes)::integer * 100
        + extract(month FROM inicio_mes)::integer
    ) STORED PRIMARY KEY,
    anio integer GENERATED ALWAYS AS (
        extract(year FROM inicio_mes)::integer
    ) STORED,
    trimestre integer GENERATED ALWAYS AS (
        extract(quarter FROM inicio_mes)::integer
    ) STORED,
    numero_mes integer GENERATED ALWAYS AS (
        extract(month FROM inicio_mes)::integer
    ) STORED
);

CREATE TABLE IF NOT EXISTS analitica.dim_provincia (
    provincia_key integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS analitica.dim_distribuidora (
    distribuidora_key integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre_canonico text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS analitica.dim_tipo_cliente (
    tipo_cliente_key integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE,
    definicion text
);

CREATE TABLE IF NOT EXISTS analitica.dim_serie_recepcion (
    serie_key integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    grupo_receptor text NOT NULL,
    origen_reportado text NOT NULL,
    gasoducto_reportado text NOT NULL,
    UNIQUE (grupo_receptor, origen_reportado, gasoducto_reportado)
);

CREATE TABLE IF NOT EXISTS analitica.dim_rama_actividad (
    rama_key integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE,
    clasificacion text,
    referencia_ciiu text
);

CREATE TABLE IF NOT EXISTS analitica.fact_entrega_gas (
    mes_key integer NOT NULL REFERENCES analitica.dim_mes,
    provincia_key integer NOT NULL REFERENCES analitica.dim_provincia,
    distribuidora_key integer NOT NULL REFERENCES analitica.dim_distribuidora,
    tipo_cliente_key integer NOT NULL REFERENCES analitica.dim_tipo_cliente,
    volumen_miles_m3 numeric NOT NULL,
    clientes_facturables bigint NOT NULL CHECK (clientes_facturables >= 0),
    PRIMARY KEY (mes_key, provincia_key, distribuidora_key, tipo_cliente_key)
);

CREATE TABLE IF NOT EXISTS analitica.fact_recepcion_gas (
    mes_key integer NOT NULL REFERENCES analitica.dim_mes,
    serie_key integer NOT NULL REFERENCES analitica.dim_serie_recepcion,
    volumen_miles_m3 numeric,
    PRIMARY KEY (mes_key, serie_key)
);

CREATE TABLE IF NOT EXISTS analitica.fact_entrega_industrial (
    mes_key integer NOT NULL REFERENCES analitica.dim_mes,
    provincia_key integer NOT NULL REFERENCES analitica.dim_provincia,
    distribuidora_key integer NOT NULL REFERENCES analitica.dim_distribuidora,
    rama_key integer NOT NULL REFERENCES analitica.dim_rama_actividad,
    volumen_miles_m3 numeric NOT NULL,
    PRIMARY KEY (mes_key, provincia_key, distribuidora_key, rama_key)
);
