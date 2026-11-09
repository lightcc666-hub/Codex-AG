"""Linux stdlib microtests with an exclusive private output directory."""
import resource
resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))
resource.setrlimit(resource.RLIMIT_CPU, (5, 5))

import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import socket
import sys
import time
import unittest

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output_directory', help='New directory; its parent must already exist')
args = parser.parse_args()
output = Path(args.output_directory).absolute()
if output.exists() or output.is_symlink():
    parser.error('OUTPUT_DIRECTORY_ALREADY_EXISTS')
output.mkdir(mode=0o700)  # Exclusive; never adopt even an existing empty directory.

network_attempts = []
def no_network(*a, **kw):
    network_attempts.append(True)
    raise AssertionError('NO_NETWORK_ALLOWED_IN_FIXED_SYNTHETIC_TESTS')
socket.socket = no_network
socket.create_connection = no_network
sys.dont_write_bytecode = True

started = time.monotonic()
source = Path(__file__).resolve().parent
with (output / 'run.stderr').open('x') as log, (output / 'run.stdout').open('x') as stdout:
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(log):
        import test_contract
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_contract)
        if suite.countTestCases() != 13:
            raise RuntimeError('EXPECTED_FIXED_THIRTEEN_TESTS')
        outcome = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    hashes = {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
              for name in ('fixture_plan.py', 'test_contract.py', 'run_checks.py')}
    value = {'scope': 'PROJECT_FIXED_SYNTHETIC_REVISION_NO_VENDOR_ADAPTER',
             'tests': outcome.testsRun, 'failures': len(outcome.failures), 'errors': len(outcome.errors),
             'passed': outcome.wasSuccessful(), 'elapsed_seconds': time.monotonic() - started,
             'cpu_seconds': usage.ru_utime + usage.ru_stime, 'max_rss_kib': usage.ru_maxrss,
             'address_space_limit_bytes': 64 * 1024 * 1024,
             'cpu_limit_seconds': 5, 'network_attempts': len(network_attempts),
             'fake_account_audit': test_contract.AUDIT, 'provider_connected': False,
             'real_account_verified': False, 'real_forward_days': 0, 'live_enabled': False,
             'reused_fake_dispatcher_sha256': test_contract.SOURCE_SHA, 'source_sha256': hashes}
    with (output / 'result.json').open('x') as result:
        result.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    stdout.write(json.dumps(value, ensure_ascii=False) + '\n')
print(json.dumps({'tests': outcome.testsRun, 'passed': outcome.wasSuccessful()}))
raise SystemExit(0 if outcome.wasSuccessful() and not network_attempts else 1)
