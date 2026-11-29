"""Create or promote an administrator:  python -m app.scripts.create_admin you@example.com 'Password123' ["Name"]
Admins can't be created through public signup."""
import sys

from app.core.database import SessionLocal
from app.services.reference import ensure_admin, seed_reference_data


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("usage: python -m app.scripts.create_admin EMAIL PASSWORD [NAME]")
    with SessionLocal() as db:
        seed_reference_data(db)
        user = ensure_admin(db, sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "EURECAA Admin")
        print(f"Admin ready: {user.email}")


if __name__ == "__main__":
    main()
