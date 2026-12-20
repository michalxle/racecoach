"""Kopia bazy z wiersza poleceń, także podczas działania centrali. Panel robi kopie sam (backups.py)."""
import argparse
from pathlib import Path

from .backups import snapshot


def main():
    parser = argparse.ArgumentParser(description="Kopia danych RaceCoach podczas działania serwera")
    parser.add_argument("--data", required=True, help="Folder zawierający racecoach.sqlite3")
    parser.add_argument("--output", required=True, help="Nowy plik kopii (nie nadpisuje istniejącego)")
    args = parser.parse_args()
    source_path, output_path = Path(args.data).resolve() / "racecoach.sqlite3", Path(args.output).resolve()
    if not source_path.is_file():
        parser.error("Nie znaleziono bazy danych")
    if output_path.exists():
        raise FileExistsError(output_path)
    snapshot(source_path, output_path)
    print("Kopia zapisana:", output_path)


if __name__ == "__main__":
    main()
