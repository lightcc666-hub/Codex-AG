"""Reuse the pinned previous driver with a private compressed coordinator only."""
import hashlib
import json
from pathlib import Path
import sys
import types
import zlib

from compressed import load


def main():
    folder = Path(__file__).resolve().parents[1] / 'segmented-compute-20261108'
    source = (folder / 'measure.py').read_bytes()
    expected = '873a26c57893c232602c7e0ba62ab7f09c54608e33f074b580e222abb1ff3bc7'
    if hashlib.sha256(source).hexdigest() != expected:
        raise ValueError('PINNED_DRIVER_CHANGED')
    sys.path.insert(0, str(folder))
    driver = types.ModuleType('_private_compressed_measurement')
    driver.__file__ = str(folder / 'measure.py')
    exec(compile(source, driver.__file__, 'exec'), driver.__dict__)
    variant = load()
    driver.Coordinator = variant.Coordinator
    driver.Rejected = variant.Rejected
    output = Path(sys.argv[sys.argv.index('--output') + 1]).absolute()
    driver.main()
    # A normal return means the driver exclusively created a NEW case and its
    # result. Never write an extra file after a rejected/existing-output error.
    facts = {'version': variant.VERSION, 'base_sha256': variant.BASE_SHA256,
             'driver_sha256': expected, 'zlib_runtime': zlib.ZLIB_RUNTIME_VERSION,
             'stats': variant.codec_stats(), 'production_eligible': False}
    with (output / 'compression.json').open('x') as handle:
        json.dump(facts, handle, indent=2); handle.write('\n')
    print(json.dumps(facts), flush=True)


if __name__ == '__main__': main()
