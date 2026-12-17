"""Management commands.

    python -m app.cli create-admin <username>   # prompts for the password
    python -m app.cli guard                     # exits 1 when MOVED_TO is set or a secret is the example one
    python -m app.cli bootstrap                 # creates the first admin from env when no users exist
    python -m app.cli seed-example              # example data: one POS day from the owner's Excel, written off
    python -m app.cli recipes check             # which bar recipes can be offered as norms, and what is missing
    python -m app.cli recipes seed              # create the bar products whose SKU and size are known
    python -m app.cli recipes apply             # set the norm of POS items without one from their complete recipe
"""

import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.security import hash_password
from app.db import get_sessionmaker
from app.models import Role, User


def create_admin(username: str, password: str) -> None:
    with get_sessionmaker()() as db:
        if db.scalar(select(User).where(func.lower(User.username) == username.lower())):
            sys.exit(f"User '{username}' already exists")
        db.add(
            User(
                username=username,
                full_name="",
                password_hash=hash_password(password),
                role=Role.admin,
                is_active=True,
                token_version=0,
            )
        )
        db.commit()
    print(f"Admin '{username}' created")


def bootstrap() -> None:
    s = get_settings()
    with get_sessionmaker()() as db:
        if db.scalar(select(func.count()).select_from(User)):
            return
    if not (s.initial_admin_username and s.initial_admin_password):
        print(
            "No users yet. Set INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD "
            "or run: python -m app.cli create-admin <name>"
        )
        return
    if len(s.initial_admin_password) < 8:
        sys.exit("INITIAL_ADMIN_PASSWORD must be at least 8 characters")
    create_admin(s.initial_admin_username, s.initial_admin_password)


# The values of .env.example: the repository is public, so a secret left at them is known to everyone - a JWT signed
# with it is any user, admin included (audit, reply 374 F2; reviewer, reply 375).
EXAMPLE_JWT_SECRET = "change-me-to-a-long-random-string-at-least-32-chars"
EXAMPLE_DB_PASSWORD = "change-me-db-password"


def guard() -> None:
    s = get_settings()
    if s.jwt_secret == EXAMPLE_JWT_SECRET:
        sys.exit("JWT_SECRET in .env is still the value from .env.example, which everyone knows.\n"
                 "Not starting: set a long random one (e.g. openssl rand -hex 32).")
    if make_url(s.database_url).password == EXAMPLE_DB_PASSWORD:
        sys.exit("POSTGRES_PASSWORD in .env is still the value from .env.example.\n"
                 "Not starting: set a long random one before the database is first created.")
    moved_to = s.moved_to.strip()
    if moved_to:
        sys.exit(
            f"MOVED_TO is set in .env: the app now runs at {moved_to}, and this database is an old copy.\n"
            "Not starting, so that nobody enters data here (README, 'Two copies')."
        )


def main(argv: list[str]) -> None:
    if len(argv) >= 2 and argv[0] == "create-admin":
        pw = getpass.getpass("Password: ")
        if len(pw) < 8 or pw != getpass.getpass("Repeat: "):
            sys.exit("Passwords must match and be at least 8 characters")
        create_admin(argv[1], pw)
    elif argv[:1] == ["guard"]:
        guard()
    elif argv[:1] == ["bootstrap"]:
        bootstrap()
    elif argv[:1] == ["seed-example"]:
        from app.services.example import seed_example

        with get_sessionmaker()() as db:
            print(seed_example(db))
    elif argv[:1] == ["recipes"] and argv[1:] in (["check"], ["seed"], ["apply"]):
        recipes_command(argv[1])
    else:
        sys.exit(__doc__)


def recipes_command(cmd: str) -> None:
    from app.models import PosItem
    from app.services import recipes

    lib = recipes.load()
    if lib is None:
        sys.exit(f"No recipes file at {recipes.recipes_path()}")
    with get_sessionmaker()() as db:
        if cmd == "seed":
            created, skipped = recipes.seed_products(db, lib)
            db.commit()
            print(f"created {len(created)} product(s)" + "".join(f"\n  + {c}" for c in created))
            print(f"skipped {len(skipped)}" + "".join(f"\n  - {s}" for s in skipped))
            return
        if cmd == "apply":
            done, waiting = recipes.apply_norms(db, lib)
            db.commit()
            print(f"norm set for {len(done)} POS item(s)" + "".join(f"\n  + {x}" for x in done))
            print(f"waiting {len(waiting)}" + "".join(f"\n  - {x}" for x in waiting))
            return
        names = {recipes.normalize(n) for n in db.scalars(select(PosItem.name))}
        cat = recipes.Catalog(db, lib)
        ready = 0
        for d in lib.drinks:
            _, _, missing = recipes.resolve(db, lib, d, cat)
            ready += not missing
            seen = "POS" if any(recipes.normalize(n) in names for n in [d.name, *d.aliases]) else "   "
            print(f"{'OK  ' if not missing else 'WAIT'} {seen} {d.name}" + ("" if not missing else "  <- " + "; ".join(missing)))
        print(f"{ready} of {len(lib.drinks)} recipes complete (POS = the drink was already sold)")


if __name__ == "__main__":
    main(sys.argv[1:])
