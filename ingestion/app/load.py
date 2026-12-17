"""Carga de reportes de ENARGAS en PostgreSQL."""

import argparse
import hashlib
import posixpath
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import cache
from itertools import islice
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb


SOURCES = (
    ("GED.xlsx", "PTU", "Cantidad"),
    ("GRT.xlsx", "Cuenca", "Volumen"),
    ("GEGU.xlsx", "Provincia", "Volumen"),
    ("GET.xlsx", "GET", "Volumen"),
    ("GETD.xlsx", "AreaLicencia", "Volumen"),
    ("Exportaciones.xlsx", "Exportaciones", "Volumen"),
    ("GLP.xlsx", "GLP", "Cantidad"),
)

GED_DIMENSIONS = ("Provincia", "Distribuidor", "TipoDeCliente", "Variable")
GRT_DIMENSIONS = ("Transportista", "Cuenca", "Gasoducto")
GEGU_DIMENSIONS = ("Provincia", "Distribuidor", "ciiu_clasif")

REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
SCHEMA_FILE = Path(__file__).resolve().parent / "modules" / "schema.sql"

DISTRIBUIDORAS_GLOSARIO = {
    "ban": "Naturgy Ban S.A.",
    "centro": "Distribuidora de Gas del Centro S.A.",
    "cuyana": "Distribuidora de Gas Cuyana S.A.",
    "gasnea": "GasNea",
    "litoral": "Litoral Gas S.A.",
    "metrogas": "Metrogas S.A.",
    "noroeste": "Naturgy Noa S.A.",
    "pampeana": "Camuzzi Gas Pampeana S.A.",
    "sur": "Camuzzi Gas del Sur S.A.",
}

TIPOS_CLIENTE_GLOSARIO = {
    "DOMICILIARIOS": "Usuarios residenciales que usan gas para fines domésticos.",
    "COMERCIALES": "Usuarios dedicados al comercio o a la prestación de servicios.",
    "ENTES OFICIALES": "Organismos públicos que utilizan gas para sus actividades.",
    "GNC": "Estaciones de servicio que comprimen y venden gas para vehículos.",
    "INDUSTRIALES": "Usuarios que elaboran productos o transforman materias primas.",
    "SDB": "Subdistribuidores que operan cañerías para abastecer a un grupo de usuarios.",
    "CENTRALES ELECTRICAS": "Usinas que usan gas para generar energía eléctrica.",
}

REGLAS_CIIU_GLOSARIO = {
    "Frigorífica": "1511",
    "Aceitera": "1514",
    "Bebidas": "1551, 1553 y 1554",
    "Alimenticia": "Resto de la división 15",
    "Textil": "Divisiones 17 y 18",
    "Cuero": "División 19",
    "Maderera": "División 20",
    "Celulósica y Papelera": "División 21",
    "Destilería": "División 23",
    "Petroquímica": "2413",
    "Química": "Resto de la división 24",
    "Caucho y Plástico": "División 25",
    "Cristalería": "2610",
    "Cementera": "2694",
    "Cerámica": "Resto de la división 26",
    "Siderurgia": "2710",
    "Metalúrgica Ferrosa": "2731 y división 28",
    "Metalúrgica No Ferrosa": "2720 y 2732",
    "Automotriz": "División 34",
    "Otras Industrias": "Resto de categoría D y otras categorías, salvo 4010 y 5050",
}


@dataclass(frozen=True)
class PivotCache:
    records_path: str
    field_names: tuple[str, ...]
    shared_items: tuple[tuple[str | None, ...], ...]


def apply_schema(conn, section):
    contents = SCHEMA_FILE.read_text(encoding="utf-8")
    _, found, body = contents.partition(f"-- sección: {section}\n")
    if not found:
        raise ValueError(f"Falta la sección {section!r} en {SCHEMA_FILE.name}")
    conn.execute(body.split("\n-- sección: ", 1)[0])


def read_xml(archive, part):
    with archive.open(part) as stream:
        return ET.parse(stream).getroot()


def relationships(archive, part):
    directory, filename = posixpath.split(part)
    rels_part = posixpath.join(directory, "_rels", f"{filename}.rels")
    targets = {}
    for relation in read_xml(archive, rels_part):
        if relation.get("TargetMode") == "External":
            continue
        target = relation.attrib["Target"]
        path = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
        kind = relation.attrib["Type"].rsplit("/", maxsplit=1)[-1]
        targets[relation.attrib["Id"]] = (kind, path)
    return targets


def locate_pivot_cache(archive, sheet_name):
    workbook_path = "xl/workbook.xml"
    workbook = read_xml(archive, workbook_path)
    workbook_rels = relationships(archive, workbook_path)

    sheet = workbook.find(f".//{{*}}sheet[@name='{sheet_name}']")
    if sheet is None:
        raise ValueError(f"No existe la hoja {sheet_name!r}")

    sheet_path = workbook_rels[sheet.attrib[REL_ID]][1]
    sheet_rels = relationships(archive, sheet_path)
    pivot_paths = [path for kind, path in sheet_rels.values() if kind == "pivotTable"]
    if len(pivot_paths) != 1:
        raise ValueError(f"{sheet_name}: se esperaba una tabla dinámica")

    cache_id = read_xml(archive, pivot_paths[0]).attrib["cacheId"]
    workbook_cache = workbook.find(f".//{{*}}pivotCache[@cacheId='{cache_id}']")
    if workbook_cache is None:
        raise ValueError(f"{sheet_name}: caché {cache_id} no declarado")

    definition_path = workbook_rels[workbook_cache.attrib[REL_ID]][1]
    definition = read_xml(archive, definition_path)
    records_path = relationships(archive, definition_path)[definition.attrib[REL_ID]][1]
    fields = definition.findall("{*}cacheFields/{*}cacheField")
    return PivotCache(
        records_path=records_path,
        field_names=tuple(field.attrib["name"] for field in fields),
        shared_items=tuple(
            tuple(item.get("v") for item in field.findall("{*}sharedItems/*"))
            for field in fields
        ),
    )


def read_cache_rows(archive, pivot):
    with archive.open(pivot.records_path) as stream:
        events = iter(ET.iterparse(stream, events=("start", "end")))
        _, root = next(events)
        ordinal = 0
        for event, element in events:
            if event != "end" or element.tag.rsplit("}", maxsplit=1)[-1] != "r":
                continue
            ordinal += 1
            if len(element) > len(pivot.field_names):
                raise ValueError(f"{pivot.records_path}: demasiados valores en fila {ordinal}")

            values = {}
            for index, cell in enumerate(element):
                value = cell.get("v")
                if cell.tag.rsplit("}", maxsplit=1)[-1] == "x":
                    value = pivot.shared_items[index][int(cell.attrib["v"])]
                values[pivot.field_names[index]] = value

            root.remove(element)
            yield ordinal, values


@contextmanager
def open_workbook(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        with ZipFile(stream) as archive:
            yield digest, archive


def copy_rows(conn, schema, table, columns, rows):
    command = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(schema, table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
    )
    count = 0
    with conn.cursor() as cursor, cursor.copy(command) as copy:
        for row in rows:
            copy.write_row(row)
            count += 1
    return count


@contextmanager
def temporary_database():
    name = f"gas_smoke_{uuid4().hex}"
    identifier = sql.Identifier(name)
    with psycopg.connect(dbname="postgres", autocommit=True, connect_timeout=5) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        print(f"Base temporal creada: {name}", flush=True)
        try:
            yield name
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))
            print(f"Base temporal eliminada: {name}", flush=True)


def smoke_test(data_dir, rows_per_file):
    missing = [name for name, _, _ in SOURCES if not (data_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Faltan archivos en {data_dir}: {', '.join(missing)}")

    with temporary_database() as name:
        with psycopg.connect(dbname=name, connect_timeout=5) as conn:
            apply_schema(conn, "smoke")
            for filename, sheet, measure in SOURCES:
                print(f"Leyendo {filename} / {sheet}", flush=True)
                with open_workbook(data_dir / filename) as (digest, archive):
                    pivot = locate_pivot_cache(archive, sheet)
                    if not {"Periodo", measure}.issubset(pivot.field_names):
                        raise ValueError(f"{filename}: faltan Periodo o {measure} en el caché")
                    sample = []
                    with closing(read_cache_rows(archive, pivot)) as rows:
                        for ordinal, values in islice(rows, rows_per_file):
                            period = datetime.fromisoformat(values.pop("Periodo")).date()
                            quantity = values.pop(measure)
                            dimensions = {
                                key: value.strip() if value is not None else None
                                for key, value in values.items()
                            }
                            amount = Decimal(quantity) if quantity is not None else None
                            sample.append((ordinal, period, dimensions, amount))

                if not sample:
                    raise ValueError(f"{filename}: el caché está vacío")

                report_id = conn.execute("""
                    INSERT INTO reporte_prueba (archivo, hoja, cache_xml, sha256)
                    VALUES (%s, %s, %s, %s)
                    RETURNING reporte_id
                """, (filename, sheet, pivot.records_path, digest)).fetchone()[0]

                copy_rows(
                    conn, "public", "registro_prueba",
                    ("reporte_id", "ordinal", "periodo", "dimensiones", "cantidad"),
                    (
                        (report_id, ordinal, period, Jsonb(dimensions), amount)
                        for ordinal, period, dimensions, amount in sample
                    ),
                )

                loaded = conn.execute("""
                    SELECT ordinal, periodo, dimensiones, cantidad
                    FROM registro_prueba
                    WHERE reporte_id = %s
                    ORDER BY ordinal
                """, (report_id,)).fetchall()
                if loaded != sample:
                    raise RuntimeError(f"{filename}: la muestra guardada no coincide")
                print(f"  {len(loaded)} filas verificadas. Primer registro: {loaded[0]}", flush=True)

        print("Prueba completada para los siete Excel.", flush=True)


def report_rows(archive, pivot, dimensions, measure, *, nullable=False):
    required = {"Periodo", *dimensions, measure}
    missing = required.difference(pivot.field_names)
    if missing:
        raise ValueError(f"{pivot.records_path}: faltan campos {sorted(missing)}")

    for ordinal, values in read_cache_rows(archive, pivot):
        period = values.get("Periodo") or ""
        labels = tuple((values.get(field) or "").strip() for field in dimensions)
        quantity = (values.get(measure) or "").strip()

        try:
            month = datetime.fromisoformat(period).date()
            amount = Decimal(quantity) if quantity else None
        except (ValueError, ArithmeticError) as error:
            raise ValueError(f"{pivot.records_path}: fila {ordinal} inválida") from error

        if month.day != 1 or not all(labels):
            raise ValueError(f"{pivot.records_path}: fecha o dimensión inválida en fila {ordinal}")
        if amount is None and not nullable:
            raise ValueError(f"{pivot.records_path}: falta {measure} en fila {ordinal}")
        if amount is not None and not amount.is_finite():
            raise ValueError(f"{pivot.records_path}: cantidad inválida en fila {ordinal}")

        yield ordinal, month, labels, amount


def load_ged(data_dir):
    with open_workbook(data_dir / "GED.xlsx") as (digest, archive):
        pivot = locate_pivot_cache(archive, "PTU")
        with psycopg.connect(connect_timeout=5) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('ingesta.ged'))")
            apply_schema(conn, "ged")

            report = conn.execute("""
                INSERT INTO ingesta.ged_reporte (sha256)
                VALUES (%s)
                ON CONFLICT DO NOTHING
                RETURNING sha256
            """, (digest,)).fetchone()
            if report is None:
                print("GED: este archivo ya se cargó.")
                return

            rows = report_rows(archive, pivot, GED_DIMENSIONS, "Cantidad")
            count = copy_rows(
                conn, "ingesta", "ged_fila",
                ("sha256", "ordinal", "mes", "provincia", "distribuidora",
                 "tipo_cliente", "variable", "cantidad"),
                ((digest, ordinal, month, *labels, amount)
                 for ordinal, month, labels, amount in rows),
            )
            if count == 0:
                raise ValueError("GED: el libro no contiene registros")

            totals = conn.execute("""
                SELECT variable, count(*), sum(cantidad)
                FROM ingesta.ged_fila
                WHERE sha256 = %s
                GROUP BY variable
                ORDER BY variable
            """, (digest,)).fetchall()

    for variable, count, total in totals:
        print(f"GED {variable}: {count} filas, suma de control {total}")


def monthly_records(rows, report_id, zone_id, catalog_id):
    pairs = {}
    for ordinal, month, labels, amount in rows:
        province, distributor, customer, variable = labels
        values = pairs.setdefault((month, province, distributor, customer), {})
        if variable not in ("Volumen", "NroClientes") or variable in values:
            raise ValueError(f"GED: variable inesperada o repetida en fila {ordinal}")
        values[variable] = amount

    for (month, province, distributor, customer), values in pairs.items():
        key = (month, province, distributor, customer)
        if len(values) != 2:
            raise ValueError(f"GED: par incompleto para {key}")
        clients = values["NroClientes"]
        if clients < 0 or clients != clients.to_integral_value():
            raise ValueError(f"GED: cantidad de clientes inválida para {key}")

        customer_id = catalog_id("tipo_cliente", "tipo_cliente_id", ("nombre",), (customer,))
        yield (
            report_id, month, zone_id("GED", province, distributor),
            customer_id, values["Volumen"], int(clients),
        )


def reception_records(rows, report_id, catalog_id):
    for ordinal, month, labels, amount in rows:
        series_id = catalog_id(
            "serie_recepcion", "serie_id",
            ("grupo_receptor", "origen_reportado", "gasoducto_reportado"), labels,
        )
        yield report_id, ordinal, month, series_id, amount


def industrial_records(rows, report_id, zone_id, catalog_id):
    for ordinal, month, labels, amount in rows:
        province, distributor, reported_branch = labels
        branch = "Siderurgia" if reported_branch == "Siderúrgia" else reported_branch
        branch_id = catalog_id("rama_actividad", "rama_id", ("nombre",), (branch,))
        yield (
            report_id, ordinal, month, zone_id("GEGU", province, distributor),
            branch_id, reported_branch, amount,
        )


def load_transaccional(data_dir):
    sources = (
        ("GED", "PTU", GED_DIMENSIONS, "Cantidad", "entrega_mensual",
         ("reporte_id", "mes", "zona_id", "tipo_cliente_id",
          "volumen_miles_m3", "clientes_facturables")),
        ("GRT", "Cuenca", GRT_DIMENSIONS, "Volumen", "recepcion_reportada",
         ("reporte_id", "ordinal_registro", "mes", "serie_id", "volumen_miles_m3")),
        ("GEGU", "Provincia", GEGU_DIMENSIONS, "Volumen", "entrega_industrial_reportada",
         ("reporte_id", "ordinal_registro", "mes", "zona_id", "rama_id",
          "rama_reportada", "volumen_miles_m3")),
    )
    results = []

    with psycopg.connect(connect_timeout=5) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('carga.transaccional'))")
        apply_schema(conn, "transaccional")

        @cache
        def catalog_id(table, id_column, columns, values):
            names = sql.SQL(", ").join(map(sql.Identifier, columns))
            parameters = sql.SQL(", ").join(sql.Placeholder() for _ in values)
            first = sql.Identifier(columns[0])
            statement = sql.SQL("""
                INSERT INTO {} ({}) VALUES ({})
                ON CONFLICT ({}) DO UPDATE SET {} = EXCLUDED.{}
                RETURNING {}
            """).format(
                sql.Identifier("transaccional", table),
                names, parameters, names, first, first, sql.Identifier(id_column),
            )
            return conn.execute(statement, values).fetchone()[0]

        @cache
        def distributor_id(source, alias):
            name = DISTRIBUIDORAS_GLOSARIO.get(alias.casefold(), alias)
            identifier = catalog_id(
                "distribuidora", "distribuidora_id", ("nombre_canonico",), (name,)
            )
            conn.execute("""
                INSERT INTO transaccional.alias_distribuidora
                    (fuente, alias, distribuidora_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (fuente, alias) DO NOTHING
            """, (source, alias, identifier))
            return identifier

        @cache
        def zone_id(source, province, distributor):
            province_id = catalog_id("provincia", "provincia_id", ("nombre",), (province,))
            return catalog_id(
                "zona_distribucion", "zona_id", ("provincia_id", "distribuidora_id"),
                (province_id, distributor_id(source, distributor)),
            )

        branch_rules = [
            (catalog_id("rama_actividad", "rama_id", ("nombre",), (name,)), rule)
            for name, rule in REGLAS_CIIU_GLOSARIO.items()
        ]
        with conn.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO transaccional.tipo_cliente (nombre, definicion)
                VALUES (%s, %s)
                ON CONFLICT (nombre) DO UPDATE SET definicion = EXCLUDED.definicion
            """, TIPOS_CLIENTE_GLOSARIO.items())
            cursor.executemany("""
                INSERT INTO transaccional.regla_ciiu (rama_id, clasificacion, regla)
                VALUES (%s, 'CIIU', %s)
                ON CONFLICT (rama_id, clasificacion) DO UPDATE SET regla = EXCLUDED.regla
            """, branch_rules)

        for source, sheet, dimensions, measure, table, columns in sources:
            path = data_dir / f"{source}.xlsx"
            with open_workbook(path) as (digest, archive):
                report = conn.execute("""
                    INSERT INTO transaccional.reporte_importado
                        (conjunto_origen, archivo, hash_archivo)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (conjunto_origen, hash_archivo) DO NOTHING
                    RETURNING reporte_id
                """, (source, path.name, digest)).fetchone()
                if report is None:
                    results.append(f"{source}: este archivo ya se cargó.")
                    continue

                report_id = report[0]
                pivot = locate_pivot_cache(archive, sheet)
                if source == "GRT" and pivot != locate_pivot_cache(archive, "Gasoducto"):
                    raise ValueError("GRT: Cuenca y Gasoducto ya no comparten el caché")

                rows = report_rows(archive, pivot, dimensions, measure, nullable=source == "GRT")
                # Resolver las claves antes de abrir COPY en esta misma conexión.
                if source == "GED":
                    records = list(monthly_records(rows, report_id, zone_id, catalog_id))
                elif source == "GRT":
                    records = list(reception_records(rows, report_id, catalog_id))
                else:
                    records = list(industrial_records(rows, report_id, zone_id, catalog_id))

                if not records:
                    raise ValueError(f"{source}: el libro no contiene registros")
                count = copy_rows(conn, "transaccional", table, columns, records)
                results.append(f"{source}: {count} filas en transaccional.{table}.")

    for result in results:
        print(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    parser.add_argument("--rows-per-file", type=int, default=3)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--load-ged", action="store_true")
    modes.add_argument("--load-transaccional", action="store_true")
    args = parser.parse_args()

    if args.rows_per_file < 1:
        parser.error("--rows-per-file debe ser mayor que cero")

    try:
        if args.load_transaccional:
            load_transaccional(args.data_dir)
        elif args.load_ged:
            load_ged(args.data_dir)
        else:
            smoke_test(args.data_dir, args.rows_per_file)
    except (
        OSError, ValueError, RuntimeError, ArithmeticError,
        ET.ParseError, BadZipFile, psycopg.Error,
    ) as error:
        parser.exit(1, f"Falló la ejecución: {error}\n")


if __name__ == "__main__":
    main()
