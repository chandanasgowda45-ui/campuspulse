# Database Migration Notes

## SQL differences found and handled

| SQLite/legacy SQL | PostgreSQL handling |
|---|---|
| `sqlite3.connect()` and `sqlite3.Row` | Replaced by a SQLAlchemy engine and a compatibility row/connection wrapper. |
| `AUTOINCREMENT` primary keys | SQLAlchemy `Integer, primary_key=True` uses SQLite rowid and PostgreSQL `SERIAL`/identity behavior. |
| `?` positional placeholders | Converted by `DatabaseConnection.execute()` to SQLAlchemy `:p0`, `:p1`, and named binds. |
| `INSERT OR IGNORE` | SQLite keeps `INSERT OR IGNORE`; PostgreSQL is translated to `INSERT INTO ... ON CONFLICT DO NOTHING`. |
| `PRAGMA table_info` and `PRAGMA foreign_keys` | PRAGMA is handled in SQLite compatibility/migration code; PostgreSQL uses SQLAlchemy inspection and foreign keys in metadata. |
| `datetime('now')`, `datetime(..., 'unixepoch')`, `strftime()` | Replaced with Python `datetime` cutoff/bucket values or SQLAlchemy text parameters. |
| Legacy SQLite timestamp strings | SQLAlchemy `DateTime` columns and Python ISO timestamps are used for both dialects. |
| SQLite boolean storage | SQLAlchemy `Boolean` maps to integer-style storage in SQLite and native `BOOLEAN` in PostgreSQL. |
| Integer boolean predicates (`active=1`, `occupied=1/0`) | Replaced with PostgreSQL-native `active=true`, `active=false`, `occupied=true`, and `occupied=false`. |
| Scalar `MAX(a, b)` | Replaced with `CASE WHEN ... THEN ... ELSE 0 END`, because PostgreSQL has aggregate `MAX` rather than SQLite's scalar form. |
| `COALESCE(boolean, 0)` | Replaced with `COALESCE(boolean, false)` or removed from boolean projections. |
| Untyped nullable timestamp comparisons | Split into separate queries or cast/bind actual `datetime` values, avoiding ambiguous PostgreSQL NULL parameters. |
| SQLite `MAX`/`COALESCE` | Kept as portable SQL where supported; period buckets are aggregated in Python to avoid dialect-specific date functions. |
| Direct in-process SQLite worker connection | Worker and API routes use the shared `get_db()` SQLAlchemy connection. |

## Configuration

- Default: `DATABASE_URL=sqlite:///campuspulse.db`
- PostgreSQL: `DATABASE_URL=postgresql://user:password@host:5432/campuspulse`
- Optional PostgreSQL test: `TEST_DATABASE_URL=postgresql://...`
- SQLite remains the default for local development and pytest.

## Migration

Create the PostgreSQL schema with the versioned migration:

```bat
.venv\Scripts\python.exe -c "from sqlalchemy import create_engine; from database.models import metadata; metadata.create_all(create_engine('postgresql://...'))"
```

Copy existing SQLite data:

```bat
.venv\Scripts\python.exe scripts/migrate_sqlite_to_postgres.py --sqlite campuspulse.db --postgres "postgresql://..."
```
