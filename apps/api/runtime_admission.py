"""Production entrypoint platform boundary; no candidate or environment bypass."""
import sys


def require_workbench_platform():
    if sys.platform != 'linux':
        raise RuntimeError('WINDOWS_WORKBENCH_NOT_VALIDATED')
