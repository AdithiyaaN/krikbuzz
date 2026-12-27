import argparse
import logging

from app.core.config import get_settings
from app.core.database import create_database_engine, create_session_factory
from app.services.users import bootstrap_admin

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Krikbuzz Live administrative commands")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "bootstrap-admin",
        help="Promote the existing account matching configured ADMIN_EMAIL",
    )
    arguments = parser.parse_args()

    if arguments.command == "bootstrap-admin":
        settings = get_settings()
        engine = create_database_engine(settings, application_name="krikbuzz-cli")
        try:
            session_factory = create_session_factory(engine)
            with session_factory() as db:
                user = bootstrap_admin(db, str(settings.admin_email))
                print(f"Administrator role enabled for {user.email}")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
