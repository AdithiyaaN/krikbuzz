"""Run the durable AI commentary worker as an independent process."""

import asyncio
from app.core.config import get_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.logging import configure_logging
from app.services.ai import create_text_provider
from app.services.commentary import run_commentary_worker


async def _run() -> None:
    settings = get_settings()
    engine = create_database_engine(settings, application_name="krikbuzz-commentary")
    try:
        await run_commentary_worker(create_session_factory(engine), create_text_provider(settings), settings)
    finally:
        engine.dispose()


def main() -> None:
    configure_logging()
    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
