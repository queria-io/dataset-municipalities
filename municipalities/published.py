"""Read published municipal tables during a schema migration."""

import duckdb


def columns(con: duckdb.DuckDBPyConnection, schema: str, tables: tuple[str, ...]) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for dataset, table, column in con.execute(
        "SELECT database_name, table_name, column_name FROM duckdb_columns() "
        "WHERE schema_name = ? AND table_name IN (SELECT unnest(?))",
        [schema, list(tables)],
    ).fetchall():
        found.setdefault((dataset, table), set()).add(column)
    return found


def select_with_renames(table: str, names: set[str], renames: dict[str, str]) -> str:
    """Normalize legacy columns without duplicating a column already published under its new name."""
    exclude = ", ".join(f'"{old}"' for old, new in renames.items() if old in names and new in names)
    rename = ", ".join(f'"{old}" AS "{new}"' for old, new in renames.items() if old in names and new not in names)
    selection = "*"
    if exclude:
        selection += f" EXCLUDE ({exclude})"
    if rename:
        selection += f" RENAME ({rename})"
    return f"SELECT {selection} FROM {table}"
