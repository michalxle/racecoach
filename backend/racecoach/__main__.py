import argparse
import os
from pathlib import Path


def reset_password(data_dir, email):
    """Awaryjna zmiana hasła na komputerze centrali; działa także przy uruchomionej centrali."""
    import getpass
    from .app import ROOT
    from .db import Database
    from .security import password_hash
    db = Database(Path(data_dir or os.getenv("RACECOACH_DATA") or ROOT / ".local" / "live") / "racecoach.sqlite3")
    try:
        row = db.one("SELECT id,name FROM users WHERE email=?", (email.strip().lower(),))
        if not row:
            raise SystemExit("Nie ma konta o tym adresie")
        password = getpass.getpass(f"Nowe hasło dla {row['name']} (min. 10 znaków): ")
        if len(password) < 10 or password != getpass.getpass("Powtórz hasło: "):
            raise SystemExit("Hasło jest za krótkie albo powtórzone inaczej – nic nie zmieniono")
        with db.transaction() as c:
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash(password), row["id"]))
            c.execute("DELETE FROM auth_sessions WHERE user_id=?", (row["id"],))
        print("Hasło zmienione.")
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="RaceCoach — serwer szkoleniowy")
    parser.add_argument("--demo", action="store_true", help="Jawnie włącz syntetyczne stanowiska i dane demonstracyjne")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", default=None)
    parser.add_argument("--reset-password", metavar="E-MAIL", help="Ustaw nowe hasło konta (gdy nikt nie może się zalogować) i zakończ")
    args = parser.parse_args()
    if args.reset_password:
        return reset_password(args.data, args.reset_password)
    # Serwer AC podaje stanowiskom adres skryptów CSP centrali (np. jazda bez kolizji).
    os.environ["RACECOACH_PORT"] = str(args.port)
    import uvicorn
    from .app import create_app
    uvicorn.run(create_app(args.data, demo=args.demo), host=args.host, port=args.port, access_log=False)


if __name__ == "__main__":
    main()
