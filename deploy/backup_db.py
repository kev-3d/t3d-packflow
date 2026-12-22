"""Consistent copy of the PackFlow SQLite database, used by export.ps1 inside the image.

Usage: python backup_db.py SOURCE.db DEST.db
Uses SQLite's online backup API (safe while the app is writing), then runs an
integrity check and prints row counts so the copy can be compared with the source.
"""
import sqlite3
import sys


def main(source: str, dest: str) -> int:
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(dest)
    src.backup(dst)
    src.close()
    status = dst.execute("PRAGMA integrity_check").fetchone()[0]
    tables = [r[0] for r in dst.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    for table in tables:
        rows = dst.execute('SELECT COUNT(*) FROM "%s"' % table.replace('"', '""')).fetchone()[0]
        print(f"  {table}: {rows}")
    dst.close()
    if status != "ok":
        print(f"  integrity_check FAILED: {status}")
        return 1
    print("  integrity_check: ok")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
