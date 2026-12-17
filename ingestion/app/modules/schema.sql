-- sección: smoke
CREATE TABLE reporte_prueba (
    reporte_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    archivo text NOT NULL UNIQUE,
    hoja text NOT NULL,
    cache_xml text NOT NULL,
    sha256 text NOT NULL
);

CREATE TABLE registro_prueba (
    reporte_id bigint NOT NULL REFERENCES reporte_prueba,
    ordinal integer NOT NULL,
    periodo date NOT NULL,
    dimensiones jsonb NOT NULL,
    cantidad numeric,
    PRIMARY KEY (reporte_id, ordinal)
);

-- sección: ged
CREATE SCHEMA IF NOT EXISTS ingesta;

CREATE TABLE IF NOT EXISTS ingesta.ged_reporte (
    sha256 text PRIMARY KEY,
    importado_en timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ingesta.ged_fila (
    sha256 text NOT NULL REFERENCES ingesta.ged_reporte,
    ordinal integer NOT NULL,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    provincia text NOT NULL,
    distribuidora text NOT NULL,
    tipo_cliente text NOT NULL,
    variable text NOT NULL CHECK (variable IN ('Volumen', 'NroClientes')),
    cantidad numeric NOT NULL,
    CHECK (
        variable <> 'NroClientes'
        OR (cantidad >= 0 AND cantidad = trunc(cantidad))
    ),
    PRIMARY KEY (sha256, ordinal),
    UNIQUE (sha256, mes, provincia, distribuidora, tipo_cliente, variable)
);

-- sección: transaccional
CREATE SCHEMA IF NOT EXISTS transaccional;

CREATE TABLE IF NOT EXISTS transaccional.reporte_importado (
    reporte_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conjunto_origen text NOT NULL,
    archivo text NOT NULL,
    hash_archivo text NOT NULL,
    importado_en timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conjunto_origen, hash_archivo)
);

CREATE TABLE IF NOT EXISTS transaccional.provincia (
    provincia_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS transaccional.distribuidora (
    distribuidora_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre_canonico text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS transaccional.alias_distribuidora (
    fuente text NOT NULL,
    alias text NOT NULL,
    distribuidora_id integer NOT NULL REFERENCES transaccional.distribuidora,
    PRIMARY KEY (fuente, alias)
);

CREATE TABLE IF NOT EXISTS transaccional.zona_distribucion (
    zona_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provincia_id integer NOT NULL REFERENCES transaccional.provincia,
    distribuidora_id integer NOT NULL REFERENCES transaccional.distribuidora,
    UNIQUE (provincia_id, distribuidora_id)
);

CREATE TABLE IF NOT EXISTS transaccional.tipo_cliente (
    tipo_cliente_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE,
    definicion text
);

CREATE TABLE IF NOT EXISTS transaccional.rama_actividad (
    rama_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS transaccional.regla_ciiu (
    regla_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rama_id integer NOT NULL REFERENCES transaccional.rama_actividad,
    clasificacion text NOT NULL,
    regla text NOT NULL,
    UNIQUE (rama_id, clasificacion)
);

CREATE TABLE IF NOT EXISTS transaccional.serie_recepcion (
    serie_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    grupo_receptor text NOT NULL,
    origen_reportado text NOT NULL,
    gasoducto_reportado text NOT NULL,
    UNIQUE (grupo_receptor, origen_reportado, gasoducto_reportado)
);

CREATE TABLE IF NOT EXISTS transaccional.entrega_mensual (
    reporte_id bigint NOT NULL REFERENCES transaccional.reporte_importado,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    zona_id integer NOT NULL REFERENCES transaccional.zona_distribucion,
    tipo_cliente_id integer NOT NULL REFERENCES transaccional.tipo_cliente,
    volumen_miles_m3 numeric NOT NULL,
    clientes_facturables bigint NOT NULL CHECK (clientes_facturables >= 0),
    PRIMARY KEY (reporte_id, mes, zona_id, tipo_cliente_id)
);

CREATE TABLE IF NOT EXISTS transaccional.recepcion_reportada (
    reporte_id bigint NOT NULL REFERENCES transaccional.reporte_importado,
    ordinal_registro integer NOT NULL,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    serie_id integer NOT NULL REFERENCES transaccional.serie_recepcion,
    volumen_miles_m3 numeric,
    PRIMARY KEY (reporte_id, ordinal_registro)
);

CREATE TABLE IF NOT EXISTS transaccional.entrega_industrial_reportada (
    reporte_id bigint NOT NULL REFERENCES transaccional.reporte_importado,
    ordinal_registro integer NOT NULL,
    mes date NOT NULL CHECK (extract(day FROM mes) = 1),
    zona_id integer NOT NULL REFERENCES transaccional.zona_distribucion,
    rama_id integer NOT NULL REFERENCES transaccional.rama_actividad,
    rama_reportada text NOT NULL,
    volumen_miles_m3 numeric NOT NULL,
    PRIMARY KEY (reporte_id, ordinal_registro)
);
