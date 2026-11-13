"""Bounded, self-authored Qlib Alpha158/LGB verification; never starts the app.

This is an offline acceptance tool, not a model publisher or market-data importer.
It creates only a NEW explicit output directory and retains failed evidence.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time


VERSION = 'qlib-official-components-synthetic-v1'
SYMBOLS = ('SH600000', 'SH600036', 'SZ000001')
SESSIONS = 180
FUTURE_START = 150
SEGMENTS = {'train': (60, 117), 'valid': (122, 141), 'test': (146, 179)}


def require(condition, code):
    if not condition:
        raise ValueError(code)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def resources():
    limit = Path('/sys/fs/cgroup/memory.max')
    current = Path('/sys/fs/cgroup/memory.current')
    available = None
    if limit.exists() and current.exists() and limit.read_text().strip() != 'max':
        available = int(limit.read_text()) - int(current.read_text())
    return {'workspace_free': shutil.disk_usage('/workspace').free,
            'tmp_free': shutil.disk_usage('/tmp').free, 'memory_headroom': available}


def ensure_resources():
    values = resources()
    require(values['workspace_free'] >= 1024**3, 'WORKSPACE_RESERVE')
    require(values['tmp_free'] >= 512 * 1024**2, 'TEMP_RESERVE')
    require(values['memory_headroom'] is None or values['memory_headroom'] >= 2 * 1024**3,
            'MEMORY_RESERVE')
    return values


def bind_private_environment(root):
    """Must precede every Qlib/project import; no default directory is opened."""
    require(root.is_absolute() and not root.exists(), 'NEW_ABSOLUTE_OUTPUT_REQUIRED')
    require(root.resolve().is_relative_to(Path('/tmp')), 'TEMP_OUTPUT_REQUIRED')
    root.mkdir(mode=0o700)
    for name in ('tmp', 'cache', 'mpl', 'ipython', 'tracking'):
        (root / name).mkdir(mode=0o700)
    for name in ('TMPDIR', 'TEMP', 'TMP'):
        os.environ[name] = str(root / 'tmp')
    for name, target in {'ASHARE_VAR_DIR': 'unused-app-var', 'XDG_CACHE_HOME': 'cache',
                         'MPLCONFIGDIR': 'mpl', 'IPYTHONDIR': 'ipython'}.items():
        os.environ[name] = str(root / target)
    for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[name] = '1'
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    os.environ['MLFLOW_TRACKING_URI'] = 'sqlite:///' + str(root / 'tracking/metadata.sqlite')
    # Local recorder metadata only; not a server, account, or persistent token.
    os.environ['MLFLOW_ENABLE_SYSTEM_METRICS_LOGGING'] = 'false'
    os.environ['MLFLOW_DISABLE_AGENT_HINT'] = '1'
    # Avoid tempfile's create/unlink discovery probe: this tool retains all
    # created evidence and already owns/created the explicit directory.
    tempfile.tempdir = str(root / 'tmp')
    default_var = Path(__file__).resolve().parents[1] / 'var'

    def inside(path):
        if isinstance(path, int) or os.fsdecode(path) == '/dev/null':
            return True
        return Path(os.fsdecode(path)).absolute().resolve().is_relative_to(root)

    def audit(event, args):
        if event in ('socket.connect', 'socket.bind'):
            raise RuntimeError('COMPONENT_NETWORK_FORBIDDEN')
        targets = []
        if event == 'open':
            path, mode, flags = args
            if not isinstance(path, int) and Path(os.fsdecode(path)).absolute().resolve().is_relative_to(default_var):
                raise RuntimeError('DEFAULT_VAR_FORBIDDEN')
            if any(c in (mode or '') for c in 'wax+') or (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                targets = [path]
        elif event == 'sqlite3.connect':
            targets = [] if args[0] == ':memory:' else [args[0]]
        elif event in ('os.mkdir', 'os.chmod', 'os.truncate'):
            targets = [args[0]]
        elif event in ('os.remove', 'os.rmdir'):
            raise RuntimeError('COMPONENT_DELETE_FORBIDDEN')
        elif event in ('os.rename', 'os.link', 'os.symlink'):
            targets = list(args[:2])
        if any(not inside(path) for path in targets):
            raise RuntimeError('COMPONENT_WRITE_OUTSIDE_OUTPUT:' + event)

    sys.addaudithook(audit)
    os.chdir(root)


def self_authored_fixture():
    """Weekdays are an invented session axis, NOT an exchange calendar."""
    dates = []
    current = date(2024, 1, 2)
    while len(dates) < SESSIONS:
        if current.weekday() < 5:
            dates.append(current.isoformat())
        current += timedelta(days=1)
    rows = {}
    for stock, symbol in enumerate(SYMBOLS):
        values = []
        for i, day in enumerate(dates):
            close = round(18 + 6 * stock + i * .012 + math.sin(i / (4 + stock)) * .7, 4)
            opening = round(close + math.cos(i / 3 + stock) * .11, 4)
            high, low = round(max(close, opening) + .18, 4), round(min(close, opening) - .16, 4)
            volume = 900_000 + stock * 31_000 + i * 1_000 + int(21_000 * math.sin(i / 7 + stock))
            vwap = round((opening + close + high + low) / 4, 4)
            values.append({'date': day, 'open': opening, 'high': high, 'low': low, 'close': close,
                           'volume': volume, 'amount': round(volume * vwap, 4), 'vwap': vwap,
                           'factor': 1.0, 'available_at': day + 'T15:05:00+08:00'})
        rows[symbol] = values
    return dates, rows


def write_provider(root, dates, rows):
    import numpy as np
    root.mkdir(mode=0o700)
    (root / 'calendars').mkdir(); (root / 'instruments').mkdir(); (root / 'features').mkdir()
    (root / 'calendars/day.txt').write_text('\n'.join(dates) + '\n')
    (root / 'instruments/all.txt').write_text(''.join(f'{s}\t{dates[0]}\t{dates[-1]}\n' for s in SYMBOLS))
    hashes = {}
    for symbol in SYMBOLS:
        path = root / 'features' / symbol.lower(); path.mkdir()
        require(len(rows[symbol]) == len(dates), 'PROVIDER_SESSION_COUNT')
        for field in ('open', 'high', 'low', 'close', 'volume', 'amount', 'vwap', 'factor'):
            # Official Qlib local FeatureStorage: float32 start index then values.
            data = np.array([0] + [r[field] for r in rows[symbol]], dtype='<f4').tobytes()
            target = path / (field + '.day.bin')
            with target.open('xb') as out: out.write(data)
            hashes[str(target.relative_to(root))] = sha(data)
    return hashes


def official_handler(provider, tracking, dates):
    import qlib
    from qlib.contrib.data.handler import Alpha158
    qlib.init(provider_uri=str(provider), region='cn', auto_mount=False,
              kernels=1, joblib_backend='threading', expression_cache=None, dataset_cache=None,
              logging_level=30, exp_manager={'class': 'MLflowExpManager', 'module_path': 'qlib.workflow.expm',
                  'kwargs': {'uri': os.environ['MLFLOW_TRACKING_URI'], 'default_exp_name': 'self-authored-components'}})
    return Alpha158(instruments=list(SYMBOLS), start_time=dates[0], end_time=dates[-1],
                    fit_start_time=dates[60], fit_end_time=dates[117])


def fit_official_lgb(handler, dates, experiment):
    import numpy as np
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.workflow import R
    segments = {name: (dates[start], dates[end]) for name, (start, end) in SEGMENTS.items()}
    dataset = DatasetH(handler=handler, segments=segments)
    parameters = {'loss': 'mse', 'early_stopping_rounds': 5, 'num_boost_round': 24,
                  'learning_rate': .05, 'num_leaves': 7, 'max_depth': 3, 'min_data_in_leaf': 8,
                  'num_threads': 1, 'seed': 17, 'feature_fraction_seed': 17,
                  'bagging_seed': 17, 'data_random_seed': 17,
                  'deterministic': True, 'force_col_wise': True}
    frames = {name: dataset.prepare(name, col_set=['feature', 'label'], data_key=DataHandlerLP.DK_L)
              for name in ('train', 'valid')}
    for frame in frames.values():
        require(not frame.empty and np.isfinite(frame.to_numpy()).all(), 'LGB_INVALID_LEARNING_ROWS')
    model = LGBModel(**parameters)
    # A private SQLite MLflow backend avoids the obsolete file backend and
    # Qlib 0.9.7's misplaced file-URI creation lock. No model code is replaced.
    from mlflow.tracking import MlflowClient
    client = MlflowClient(tracking_uri=os.environ['MLFLOW_TRACKING_URI'])
    require(client.get_experiment_by_name(experiment) is None, 'NEW_EXPERIMENT_REQUIRED')
    client.create_experiment(experiment)
    with R.start(experiment_name=experiment):
        model.fit(dataset, verbose_eval=0)
        prediction = model.predict(dataset, segment='test')
    infer = dataset.prepare('test', col_set=['feature', 'label'], data_key=DataHandlerLP.DK_I)
    require(prediction.index.equals(infer.index), 'LGB_PREDICTION_INDEX')
    require(np.isfinite(prediction.to_numpy()).all(), 'LGB_PREDICTION_NONFINITE')
    require(len(prediction) == 102 and infer['label'].isna().sum().sum() == 6, 'LGB_UNKNOWN_LABEL_ROWS_DROPPED')
    for name, (start, end) in SEGMENTS.items():
        if name != 'test':
            next_start = SEGMENTS['valid' if name == 'train' else 'test'][0]
            require(end + 2 < next_start, 'LGB_UNMATURED_LABEL')
    model_text = model.model.model_to_string()
    return {'model_class': 'qlib.contrib.model.gbdt.LGBModel', 'parameters': parameters,
            'segments': segments, 'counts': {**{k: len(v) for k, v in frames.items()},
                'inference': len(prediction), 'unknown_label_inference': 6},
            'learning_key': 'DK_L', 'prediction_key': 'DK_I',
            'best_iteration': model.model.best_iteration, 'model_sha256': sha(model_text.encode()),
            'prediction': [{'date': dt.strftime('%Y-%m-%d'), 'symbol': symbol, 'score': float(score)}
                           for (dt, symbol), score in prediction.items()],
            'status': 'ACTUAL_FIT_AND_PREDICT_PASS'}


def run(root):
    started = time.monotonic()
    before = ensure_resources()
    bind_private_environment(root)
    # No application/test-helper import occurs in this tool.
    import numpy as np
    import pandas as pd
    from importlib.metadata import version
    from qlib.contrib.data.handler import Alpha158
    from qlib.data.dataset.handler import DataHandlerLP
    require(version('pyqlib') == '0.9.7' and version('lightgbm') == '4.6.0', 'COMPONENT_VERSION')
    dates, rows = self_authored_fixture()
    hashes = write_provider(root / 'provider', dates, rows)
    handler = official_handler(root / 'provider', root / 'tracking', dates)
    raw = handler.fetch(slice(None), col_set='feature', data_key=DataHandlerLP.DK_R).copy(deep=True)
    labels = handler.fetch(slice(None), col_set='label', data_key=DataHandlerLP.DK_R).copy(deep=True)
    expected_expressions, expected_names = Alpha158.get_feature_config(handler)
    require(raw.shape == (540, 158) and list(raw.columns) == expected_names, 'ALPHA158_REAL_COLUMNS')
    mature = raw.loc[pd.IndexSlice[pd.Timestamp(dates[60]):, :], :]
    require(np.isfinite(mature.to_numpy()).all(), 'ALPHA158_MATURE_NONFINITE')
    require(raw.loc[(pd.Timestamp(dates[0]), SYMBOLS[0]), 'ROC60'] != raw.loc[(pd.Timestamp(dates[0]), SYMBOLS[0]), 'ROC60'], 'ALPHA158_WARMUP_FABRICATED')
    representatives = {}
    for symbol in SYMBOLS:
        values = rows[symbol]; i = 90
        # Reproduce only independent scalar formula expectations, never create
        # same-named input features. The actual 158 columns come from the handler.
        c = float(np.float32(values[i]['close'])); o = float(np.float32(values[i]['open']))
        expected = {'KMID': (c-o)/o, 'OPEN0': o/c,
                    'VWAP0': float(np.float32(values[i]['vwap']))/c,
                    'ROC60': float(np.float32(values[i-60]['close']))/c,
                    'MA60': float(np.mean([float(np.float32(v['close'])) for v in values[i-59:i+1]]))/c,
                    'VMA60': float(np.mean([float(np.float32(v['volume'])) for v in values[i-59:i+1]]))/float(np.float32(values[i]['volume']))}
        got = raw.loc[(pd.Timestamp(dates[i]), symbol), list(expected)]
        require(np.allclose(got.values, list(expected.values()), atol=2e-6, rtol=2e-6), 'ALPHA158_FORMULA_MISMATCH')
        expected_label = float(np.float32(values[i+2]['close']))/float(np.float32(values[i+1]['close'])) - 1
        require(abs(float(labels.loc[(pd.Timestamp(dates[i]), symbol), 'LABEL0'])-expected_label) < 2e-7, 'ALPHA158_LABEL_WINDOW')
        representatives[symbol] = {'date': dates[i], 'actual': got.to_dict(), 'expected': expected,
                                   'label_actual': float(labels.loc[(pd.Timestamp(dates[i]), symbol), 'LABEL0']),
                                   'label_expected': expected_label}
    lgb = fit_official_lgb(handler, dates, 'base-self-authored')
    ensure_resources()
    changed = {s: [dict(r) for r in values] for s, values in rows.items()}
    for values in changed.values():
        for i, row in enumerate(values):
            if i >= FUTURE_START:
                for name in ('open', 'high', 'low', 'close', 'vwap'): row[name] *= 1.15 + (i % 3) * .03
                row['volume'] += 70_000
                row['amount'] = row['volume'] * row['vwap']
    changed_hashes = write_provider(root / 'future-provider', dates, changed)
    other = official_handler(root / 'future-provider', root / 'tracking', dates)
    other_raw = other.fetch(slice(None), col_set='feature', data_key=DataHandlerLP.DK_R)
    past = pd.IndexSlice[:pd.Timestamp(dates[FUTURE_START-1]), :]
    pd.testing.assert_frame_equal(raw.loc[past, :], other_raw.loc[past, :], check_exact=True)
    require(not raw.equals(other_raw), 'FUTURE_PERTURBATION_INEFFECTIVE')
    other_lgb = fit_official_lgb(other, dates, 'future-self-authored')
    require(lgb['model_sha256'] == other_lgb['model_sha256'], 'TEST_FUTURE_CHANGED_TRAINED_MODEL')
    missing = {s: [dict(r) for r in values] for s, values in rows.items()}
    missing[SYMBOLS[0]][90]['vwap'] = float('nan')
    write_provider(root / 'missing-provider', dates, missing)
    missing_handler = official_handler(root / 'missing-provider', root / 'tracking', dates)
    missing_frame = missing_handler.fetch(slice(None), col_set='feature', data_key=DataHandlerLP.DK_I)
    require(pd.isna(missing_frame.loc[(pd.Timestamp(dates[90]), SYMBOLS[0]), 'VWAP0']), 'MISSING_VWAP_SILENTLY_FILLED')
    require(not (root / 'unused-app-var').exists(), 'APP_BOOTSTRAP_OCCURRED')
    total_bytes = sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
    require(total_bytes <= 256 * 1024**2, 'COMPONENT_OUTPUT_BUDGET')
    result = {'schema': VERSION, 'synthetic': True, 'source': 'self-authored-math-fixture-not-market-data',
              'environment': {p: version(p) for p in ('pyqlib', 'lightgbm', 'numpy', 'pandas')},
              'data': {'symbols': list(SYMBOLS), 'sessions': SESSIONS, 'rows': 540,
                       'calendar': 'invented weekday session axis, not exchange calendar',
                       'price_type': 'unadjusted synthetic; no corporate actions',
                       'volume_unit': 'shares', 'amount_unit': 'CNY', 'vwap': 'amount/volume by construction',
                       'storage': 'official local float32 bin; expected rounding tolerance disclosed',
                       'file_hashes': hashes, 'future_file_hashes': changed_hashes},
              'alpha158': {'status': 'OFFICIAL_HANDLER_PROVIDER_ACTUAL_PASS', 'shape': list(raw.shape),
                           'columns': expected_names, 'expressions_sha256': sha(json.dumps(expected_expressions).encode()),
                           'rolling_windows': [5, 10, 20, 30, 60], 'warmup_sessions_excluded': 60,
                           'raw_missing_values': int(raw.isna().sum().sum()),
                           'mature_missing_values': int(mature.isna().sum().sum()),
                           'missing_vwap_preserved': True, 'future_invariant_through': dates[FUTURE_START-1],
                           'representative_formulas': representatives,
                           'label': 'close[t+2]/close[t+1]-1', 'label_terminal_offset_sessions': 2,
                           'label_holding_interval_sessions': 1,
                           'learn_processors': ['DropnaLabel', 'CSZScoreNorm(label)'], 'infer_processors': []},
              'lightgbm': lgb, 'future_test_changes_same_trained_model': True,
              'split': {'purged_partition_tail_sessions': 2, 'gap_between_partitions_sessions': 2,
                        'train_labels_end': dates[119], 'valid_labels_end': dates[143],
                        'test_labels_available_count': 96, 'model_selection': 'fixed parameters; validation early stopping only'},
              'boundaries': {'published': False, 'model_api_integrated': False, 'shadow_integrated': False,
                             'formal_admission': 'BLOCKED', 'real_forward_days': 0, 'live_enabled': False,
                             'broker_calls': 0, 'app_imported': False, 'default_var_access': False},
              'resources': {'before': before, 'after': ensure_resources(), 'output_bytes': total_bytes,
                            'seconds': time.monotonic()-started}}
    with (root / 'result.json').open('x') as out:
        json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = run(args.output)
    print(json.dumps({'result': str(args.output / 'result.json'), 'alpha158': result['alpha158']['status'],
                      'lightgbm': result['lightgbm']['status'], 'resources': result['resources']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
