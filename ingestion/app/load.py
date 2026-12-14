"""Prueba de lectura, carga y consulta de muestras reales de ENARGAS."""

import argparse
import hashlib
import posixpath
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from itertools import islice
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb


# Libro, hoja de referencia y nombre de la medida en el caché.
SOURCES = (
    ("GED.xlsx", "PTU", "Cantidad"),
    ("GRT.xlsx", "Cuenca", "Volumen"),
    ("GEGU.xlsx", "Provincia", "Volumen"),
    ("GET.xlsx", "GET", "Volumen"),
    ("GETD.xlsx", "AreaLicencia", "Volumen"),
    ("Exportaciones.xlsx", "Exportaciones", "Volumen"),
    ("GLP.xlsx", "GLP", "Cantidad"),
)
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


@dataclass(frozen=True)
class PivotCache:
    records_path: str
    field_names: tuple[str, ...]
    shared_items: tuple[tuple[str | None, ...], ...]


def read_xml(archive: ZipFile, part: str) -> ET.Element:
    with archive.open(part) as stream:
        return ET.parse(stream).getroot()


def relationships(archive: ZipFile, part: str) -> dict[str, tuple[str, str]]:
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


def locate_pivot_cache(archive: ZipFile, sheet_name: str) -> PivotCache:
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
        records_path,
        tuple(field.attrib["name"] for field in fields),
        tuple(
            tuple(item.get("v") for item in field.findall("{*}sharedItems/*"))
            for field in fields
        ),
    )


def read_cache_rows(archive: ZipFile, cache: PivotCache) -> Iterator[tuple]:
    """Devuelve el ordinal original y los valores resueltos por nombre de campo."""
    with archive.open(cache.records_path) as stream:
        events = iter(ET.iterparse(stream, events=("start", "end")))
        _, root = next(events)
        ordinal = 0
        for event, element in events:
            if event != "end" or element.tag.rsplit("}", maxsplit=1)[-1] != "r":
                continue

            if len(element) > len(cache.field_names):
                raise ValueError(f"Registro con más valores que campos en {cache.records_path}")

            ordinal += 1
            values = {}
            for index, cell in enumerate(element):
                value = cell.get("v")
                cell_type = cell.tag.rsplit("}", maxsplit=1)[-1]
                if cell_type == "x":
                    value = cache.shared_items[index][int(cell.attrib["v"])]
                values[cache.field_names[index]] = value

            root.remove(element)
            yield ordinal, values


def read_sample(path: Path, sheet_name: str, measure_name: str, limit: int) -> tuple:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()

    with ZipFile(path) as archive:
        cache = locate_pivot_cache(archive, sheet_name)
        if not {"Periodo", measure_name}.issubset(cache.field_names):
            raise ValueError(f"{path.name}: faltan Periodo o {measure_name} en el caché")

        sample = []
        rows = read_cache_rows(archive, cache)
        try:
            for ordinal, values in islice(rows, limit):
                period = datetime.fromisoformat(values.pop("Periodo")).date()
                measure = values.pop(measure_name)
                dimensions = {name: value.strip() if value is not None else None
                              for name, value in values.items()}
                sample.append((ordinal, period, dimensions,
                               Decimal(measure) if measure is not None else None))
        finally:
            rows.close()

    if not sample:
        raise ValueError(f"{path.name}: no se encontraron registros para la muestra")
    return digest, cache.records_path, sample


@contextmanager
def temporary_database() -> Iterator[str]:
    """Crea una base exclusiva para la prueba y la elimina al salir."""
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


def create_smoke_tables(conn: psycopg.Connection) -> None:
    conn.execute("""
        CREATE TABLE reporte_prueba (
            reporte_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            archivo text NOT NULL UNIQUE,
            hoja text NOT NULL,
            cache_xml text NOT NULL,
            sha256 text NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE registro_prueba (
            reporte_id bigint NOT NULL REFERENCES reporte_prueba (reporte_id),
            ordinal integer NOT NULL,
            periodo date NOT NULL,
            dimensiones jsonb NOT NULL,
            cantidad numeric,
            PRIMARY KEY (reporte_id, ordinal)
        )
    """)


def load_sample(conn: psycopg.Connection, report: tuple, sample: list) -> int:
    result = conn.execute("""
        INSERT INTO reporte_prueba (archivo, hoja, cache_xml, sha256)
        VALUES (%s, %s, %s, %s)
        RETURNING reporte_id
    """, report).fetchone()
    report_id = result[0]

    with conn.cursor().copy("""
        COPY registro_prueba (reporte_id, ordinal, periodo, dimensiones, cantidad)
        FROM STDIN
    """) as copy:
        for ordinal, period, dimensions, quantity in sample:
            copy.write_row((report_id, ordinal, period, Jsonb(dimensions), quantity))

    return report_id


def verify_sample(conn: psycopg.Connection, report_id: int, sample: list) -> None:
    loaded = conn.execute("""
        SELECT ordinal, periodo, dimensiones, cantidad
        FROM registro_prueba
        WHERE reporte_id = %s
        ORDER BY ordinal
    """, (report_id,)).fetchall()

    if loaded != sample:
        raise RuntimeError(f"La muestra guardada no coincide para el reporte {report_id}")
    first = loaded[0]
    print(f"  {len(loaded)} filas verificadas. Primer registro: {first}", flush=True)


def smoke_test(data_dir: Path, rows_per_file: int) -> None:
    missing = [filename for filename, _, _ in SOURCES if not (data_dir / filename).is_file()]
    if missing:
        raise FileNotFoundError(f"Faltan archivos en {data_dir}: {', '.join(missing)}")

    with temporary_database() as name:
        with psycopg.connect(dbname=name, connect_timeout=5) as conn:
            create_smoke_tables(conn)
            for filename, sheet, measure in SOURCES:
                print(f"Leyendo {filename} / {sheet}", flush=True)
                digest, cache_path, sample = read_sample(data_dir / filename, sheet, measure, rows_per_file)
                report_id = load_sample(conn, (filename, sheet, cache_path, digest), sample)
                verify_sample(conn, report_id, sample)
        print("Prueba completada para los siete Excel.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("/data"))
    parser.add_argument("--rows-per-file", type=int, default=3)
    args = parser.parse_args()

    if args.rows_per_file < 1:
        parser.error("--rows-per-file debe ser mayor que cero")

    try:
        smoke_test(args.data_dir, args.rows_per_file)
    except (OSError, ValueError, RuntimeError, ET.ParseError, BadZipFile, psycopg.Error) as error:
        parser.exit(1, f"Falló la prueba: {error}\n")


if __name__ == "__main__":
    main()
