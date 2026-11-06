"""Guarded managed entrypoint. Windows remains closed pending native proofs."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
from .workbench_writer import RuntimeWriter, WriterUnavailable


def create_app():
    from .process_start_gate import await_start
    await_start('api')
    if sys.platform != 'linux':
        raise WriterUnavailable('WINDOWS_WORKBENCH_NOT_VALIDATED')
    # main initializes its module app; acquiring after that import is too late.
    if 'apps.api.main' in sys.modules:
        raise WriterUnavailable('WORKBENCH_ALREADY_INITIALIZED')
    writer = RuntimeWriter(Path(os.getenv('ASHARE_VAR_DIR', 'var')))
    try:
        from .main import app
        previous = app.router.lifespan_context
        started = False
        @asynccontextmanager
        async def lifespan(application):
            nonlocal started
            if started or writer.fd is None:
                raise WriterUnavailable('WORKBENCH_LIFESPAN_REUSED')
            started = True
            try:
                async with previous(application):
                    yield
            finally:
                writer.close()
        app.router.lifespan_context = lifespan
        app.state.workbench_writer = writer
        return app
    except BaseException:
        writer.close()
        raise
