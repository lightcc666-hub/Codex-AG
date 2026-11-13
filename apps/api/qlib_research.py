"""Real Qlib research adapter; no app startup, database, broker or admission API.

The first bounded integration uses project-frozen features/labels and Qlib's
actual loader, train-only processor, DatasetH and official Ridge implementation.
Legacy model artifacts are not re-labelled as Qlib artifacts.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from importlib.metadata import version
import math
import time

from . import data, models
from .core import digest

VERSION = 'qlib-static-ridge-adapter-v1'
MANAGED_VERSION = 'daily-qlib-ridge-v1'
MAX_ROWS = 2000
MAX_SESSIONS = 200
MAX_SYMBOLS = 8


def require(condition, code):
    if not condition:
        raise ValueError(code)


def dependencies():
    result = {name: version(name) for name in ('pyqlib', 'numpy', 'pandas', 'scipy', 'scikit-learn')}
    require(result == {'pyqlib': '0.9.7', 'numpy': '2.2.5', 'pandas': '2.2.3',
                       'scipy': '1.15.3', 'scikit-learn': '1.6.1'}, 'QLIB_DEPENDENCY_VERSION')
    return result


def prepare(payload):
    """Freeze project causal inputs; DatasetH itself does not purge labels."""
    require(isinstance(payload, dict) and set(payload) == {'synthetic', 'source', 'rows', 'session_dates'}, 'QLIB_INPUT_FIELDS')
    require(payload['synthetic'] is True, 'QLIB_SYNTHETIC_STAGE_ONLY')
    require(isinstance(payload['source'], str) and 0 < len(payload['source']) <= 300, 'QLIB_SOURCE_REQUIRED')
    rows = payload['rows']; sessions = payload['session_dates']
    require(isinstance(rows, list) and 1 <= len(rows) <= MAX_ROWS, 'QLIB_ROW_BUDGET')
    require(isinstance(sessions, list) and 1 <= len(sessions) <= MAX_SESSIONS
            and all(isinstance(x, str) for x in sessions) and sessions == sorted(set(sessions)), 'QLIB_SESSION_AXIS')
    for day in sessions:
        require(datetime.strptime(day, '%Y-%m-%d').strftime('%Y-%m-%d') == day, 'QLIB_SESSION_DATE')
    explicit = {'symbol', 'date', 'open', 'high', 'low', 'close', 'volume', 'available_at', 'trade_status', 'company_action', 'price_type', 'currency', 'volume_unit'}
    require(all(isinstance(r, dict) and explicit <= r.keys() for r in rows), 'QLIB_EXPLICIT_DAILY_FACTS')
    require(all(r['price_type'] == 'raw' and r['company_action'] == 'NONE' for r in rows), 'QLIB_ACTIONS_UNSUPPORTED')
    require(len({r['symbol'] for r in rows}) <= MAX_SYMBOLS, 'QLIB_SYMBOL_BUDGET')
    keys = [(r['date'], r['symbol']) for r in rows]
    require(len(keys) == len(set(keys)), 'QLIB_DUPLICATE_ROW')
    frozen, quality = validated_rows(rows)
    config = models.ModelExperiment(dataset_id='ds_' + digest(payload)[:24])
    records, dates, observed, excluded = models.feature_rows(frozen, config, session_dates=sessions)
    splits, protocol = models.labelled_splits(records, dates, observed, config)
    require(all(len(splits[k]) >= n for k, n in {'train': 12, 'validation': 4, 'test': 4}.items()), 'QLIB_INSUFFICIENT_SAMPLES')
    start = protocol['partitions']['test']['start_date']
    inference = [r for r in records if r['date'] >= start]
    information = max((r['label_available_at'] for part in ('train', 'validation') for r in splits[part]), key=datetime.fromisoformat)
    require(all(datetime.fromisoformat(r['decision_time']) >= datetime.fromisoformat(information) for r in inference), 'QLIB_MODEL_NOT_AVAILABLE')
    return config, records, splits, protocol, inference, excluded, information, frozen, quality


def validated_rows(rows):
    bars = [data.DailyBar.model_validate(r) for r in rows]
    # Reuse quality rules, not just the Pydantic shape. canonical_rows' fallback
    # reception is ONLY this validation's wall clock; discard its derived rows.
    # Never manufacture a receipt or persist the inferred reception/event fields.
    _, quality = data.canonical_rows(bars, datetime.now(timezone.utc).isoformat())
    require(quality['status'] == 'PASS', 'QLIB_DAILY_QUALITY:' + ','.join(sorted({i['code'] for i in quality['issues']})))
    frozen = [bar.model_dump(mode='json') for bar in bars]
    # Existing feature and label builders compare timestamp strings: use one
    # UTC representation for every supplied time, including fractional seconds.
    for row, bar in zip(frozen, bars):
        for key in ('available_at', 'event_time', 'ingested_at'):
            value = getattr(bar, key)
            row[key] = value.isoformat(timespec='microseconds') if value is not None else None
    frozen.sort(key=lambda r: (r['date'], r['symbol']))
    return frozen, quality


def aligned_scores(prediction, expected):
    """Never silently zip a changed Qlib index onto project rows."""
    got = [(d.strftime('%Y-%m-%d'), s) for d, s in prediction.index]
    want = [(r['date'], r['symbol']) for r in expected]
    require(got == want and len(got) == len(set(got)), 'QLIB_PREDICTION_INDEX')
    scores = [float(v) for v in prediction.values]
    require(all(math.isfinite(v) for v in scores), 'QLIB_NONFINITE_PREDICTION')
    return scores


class QlibResearchAdapter:
    def run(self, payload):
        """Actually fit Qlib models, then compare to the project reference Ridge.

        Nothing is published or serialized as an existing model artifact. Test
        labels are used only for diagnostics after validation-based selection.
        """
        started = time.monotonic()
        environment = dependencies()
        import numpy as np
        import pandas as pd
        from qlib.data.dataset.loader import StaticDataLoader
        from qlib.data.dataset.handler import DataHandlerLP
        from qlib.data.dataset.processor import ZScoreNorm
        from qlib.data.dataset import DatasetH
        from qlib.contrib.model.linear import LinearModel

        input_hash = digest(payload)
        config, records, splits, protocol, inference, excluded, information, frozen, quality = prepare(payload)
        # Fit rows exactly equal the existing reference's purged train rows.
        # Keep ALL feature-ready test rows, including rows with unknown labels.
        chosen_rows = sorted(splits['train'] + splits['validation'] + inference, key=lambda r: (r['date'], r['symbol']))
        labels = {(r['date'], r['symbol']): r['label'] for part in splits.values() for r in part}
        index = pd.MultiIndex.from_tuples([(pd.Timestamp(r['date']), r['symbol']) for r in chosen_rows], names=['datetime', 'instrument'])
        columns = pd.MultiIndex.from_tuples([('feature', f) for f in config.factors] + [('label', 'LABEL0')])
        frame = pd.DataFrame([r['x'] + [labels.get((r['date'], r['symbol']), float('nan'))] for r in chosen_rows], index=index, columns=columns)
        original = frame.copy(deep=True)
        train_start, train_end = splits['train'][0]['date'], splits['train'][-1]['date']
        processor = ZScoreNorm(train_start, train_end, fields_group='feature')
        handler = DataHandlerLP(data_loader=StaticDataLoader(config=frame.copy(deep=True)),
                                infer_processors=[processor], learn_processors=[])
        segments = {'train': (train_start, train_end),
                    'valid': (splits['validation'][0]['date'], splits['validation'][-1]['date']),
                    'test': (inference[0]['date'], inference[-1]['date'])}
        dataset = DatasetH(handler, segments=segments)
        require(frame.equals(original), 'QLIB_INPUT_MUTATED')
        train_frame = dataset.prepare('train', col_set=['feature', 'label'], data_key=DataHandlerLP.DK_L)
        expected_train_keys = [(pd.Timestamp(r['date']), r['symbol']) for r in splits['train']]
        require(list(train_frame.index) == expected_train_keys and not train_frame.isna().any().any(), 'QLIB_TRAIN_POPULATION')
        before_handler = dataset.prepare(slice(None), col_set=['feature', 'label'], data_key=DataHandlerLP.DK_I).copy(deep=True)
        candidates = []
        for alpha in config.candidate_alphas:
            models._deadline(started + 30)
            model = LinearModel(estimator='ridge', alpha=alpha, fit_intercept=True, include_valid=False)
            model.fit(dataset)
            scores = aligned_scores(model.predict(dataset, segment='valid'), splits['validation'])
            mse = float(np.mean((np.array(scores) - np.array([r['label'] for r in splits['validation']])) ** 2))
            candidates.append((mse, alpha, model))
        mse, alpha, fitted = min(candidates, key=lambda item: (item[0], item[1]))
        q_scores = aligned_scores(fitted.predict(dataset, segment='test'), inference)
        require(dataset.prepare(slice(None), col_set=['feature', 'label'], data_key=DataHandlerLP.DK_I).equals(before_handler), 'QLIB_HANDLER_MUTATED_BY_FIT')
        reference, ref_candidates = models.train_select({'train': splits['train'], 'validation': splits['validation']}, config, started + 30)
        r_scores = models.predict_values(reference['parameters'], [r['x'] for r in inference]).tolist()
        require(digest(payload) == input_hash, 'QLIB_SOURCE_MUTATED')
        identity = {'version': VERSION, 'environment': environment, 'source': payload['source'], 'synthetic': True,
                    'input_sha256': input_hash, 'normalized_rows_sha256': digest(frozen),
                    'session_dates': payload['session_dates'], 'feature_order': config.factors, 'split_protocol': protocol,
                    'training_samples_sha256': digest(splits['train']), 'validation_samples_sha256': digest(splits['validation']),
                    'inference_features_sha256': digest(inference), 'labels': 'log(open[t+horizon+1]/open[t+1])',
                    'horizon': config.horizon, 'model_information_available_at': information}
        def batches(kind, scores):
            out = []
            for day in sorted({r['date'] for r in inference}):
                items = [(r, score) for r, score in zip(inference, scores) if r['date'] == day]
                out.append({'batch_id': 'prediction_' + digest({'identity': identity, 'kind': kind, 'date': day})[:24],
                    'model_id': kind + '_' + digest(identity)[:24], 'feature_set_id': digest(config.factors),
                    'snapshot_id': config.dataset_id, 'synthetic': True, 'source': payload['source'],
                    'model_training_synthetic': True, 'decision_time': items[0][0]['decision_time'],
                    'model_information_available_at': information, 'horizon': config.horizon,
                    'score_semantics': 'predicted_log_return_next_open_to_future_open',
                    'quality_status': 'PASS', 'rows': [{'symbol': r['symbol'], 'instrument_id': r.get('instrument_id', r['symbol']),
                        'date': r['date'], 'score': score, 'uncertainty': None, 'feature_available_at': r['feature_available_at']} for r, score in items],
                    'allowed_modes': ['research'], 'trading_authorized': False,
                    'limitations': ['OFFLINE_UNPUBLISHED_ADAPTER_COMPARISON', 'SYNTHETIC_NOT_MARKET_EVIDENCE']})
            return out
        result = {'schema': VERSION, 'identity': identity, 'excluded_samples': excluded, 'input_quality': quality,
            'qlib': {'model_class': 'qlib.contrib.model.linear.LinearModel', 'selected_alpha': alpha,
                'include_valid': False, 'fit_intercept': True, 'validation_mse': mse,
                'candidates': [{'alpha': a, 'validation_mse': m,
                    'validation': models.metrics(splits['validation'], {'mean': processor.mean_train.tolist(),
                        'scale': processor.std_train.tolist(), 'coefficients': candidate.coef_.tolist(),
                        'intercept': float(candidate.intercept_)})} for m, a, candidate in candidates],
                'processor': {'class': 'qlib.data.dataset.processor.ZScoreNorm', 'fit_start': train_start, 'fit_end': train_end,
                              'mean': processor.mean_train.tolist(), 'scale': processor.std_train.tolist()},
                'coefficients': fitted.coef_.tolist(), 'intercept': float(fitted.intercept_), 'predictions': batches('qlib_ridge', q_scores)},
            'reference': {'model_class': 'project-native-numpy-ridge', 'selected_alpha': reference['alpha'],
                          'parameters': reference['parameters'], 'candidates': ref_candidates, 'predictions': batches('native_ridge', r_scores)},
            'comparison': {'scope': 'FRAMEWORK_WIRING_AND_PREDICTION_CONTRACT_NOT_ALPHA_EVIDENCE',
                'train_count': len(splits['train']), 'validation_count': len(splits['validation']), 'test_label_count': len(splits['test']),
                'inference_count': len(inference), 'unlabelled_inference_count': sum((r['date'], r['symbol']) not in labels for r in inference),
                'maximum_absolute_score_difference': max(abs(a-b) for a, b in zip(q_scores, r_scores)),
                'explanation': 'Both Ridge objectives use an unpenalized intercept. Qlib delegates to sklearn; reference uses NumPy solve. Qlib ZScoreNorm leaves constant columns uncentered; reference centers and clamps scale<1e-12. No equality guarantee for all data.'},
            'boundaries': {'formal_admission': 'BLOCKED', 'effective_forward_days': 0, 'live_enabled': False,
                           'broker_calls': 0, 'published': False, 'managed_model_worker_integrated': False,
                           'alpha158': 'NOT_RUN', 'lightgbm': 'NOT_RUN'}}
        result['result_sha256'] = digest(result)
        return result


def compare_portfolios(result, rows, reference, rules, policy, account, end_date):
    """Same existing execution/fee implementation for both actual score streams.

    This is the project's later-session CLOSE estimator, not quant.py's OPEN
    rule simulator and not Qlib's example backtest. No ledger database writes.
    """
    from .portfolio_engine import build_target, simulate_target
    unsigned = {k: v for k, v in result.items() if k != 'result_sha256'}
    require(digest(unsigned) == result.get('result_sha256'), 'QLIB_RESULT_IDENTITY')
    require(result['identity']['synthetic'] is True, 'QLIB_SYNTHETIC_STAGE_ONLY')
    require(digest({'synthetic': True, 'source': result['identity']['source'], 'rows': rows,
                    'session_dates': result['identity']['session_dates']}) == result['identity']['input_sha256'], 'QLIB_EXECUTION_INPUT_CHANGED')
    rows, _ = validated_rows(rows)
    require(digest(rows) == result['identity']['normalized_rows_sha256'], 'QLIB_NORMALIZED_INPUT_CHANGED')
    accounts = deepcopy(account)
    reports = {}
    for name in ('qlib', 'reference'):
        batch = result[name]['predictions'][0]
        require(accounts['as_of'] == batch['decision_time'], 'QLIB_ACCOUNT_DECISION_MISMATCH')
        target = build_target(batch, deepcopy(policy), deepcopy(accounts), rows, reference, rules)
        report = simulate_target(target, rows, reference, rules, end_date)
        reports[name] = {'target': target, 'report': report}
    return {'schema': 'qlib-common-project-execution-v1', 'research_result_sha256': result['result_sha256'],
            'common_inputs_sha256': digest({'rows': rows, 'reference': reference, 'rules': rules, 'policy': policy, 'account': accounts, 'end_date': end_date}),
            'execution': 'EXISTING_PROJECT_LATER_SESSION_CLOSE_WITH_ADVERSE_SLIPPAGE_AND_FULL_DAY_VOLUME_ESTIMATE',
            'fee_semantics': 'EXISTING_SYNTHETIC_LOGICAL_ORDER_CUMULATIVE_COMMISSION_NOT_BROKER_VERIFICATION',
            'reports': reports, 'published': False, 'effective_forward_days': 0, 'live_enabled': False}


def managed_identity():
    from pathlib import Path
    return {'adapter_version': VERSION, 'adapter_sha256': digest(Path(__file__).read_bytes()),
            'dependency_lock_sha256': digest((Path(__file__).resolve().parents[2] / 'scripts/requirements-qlib-research.lock').read_bytes()),
            'installed': dependencies()}


def managed_training(rows, metadata, config):
    """Existing fenced model worker calls this; no separate queue or publisher."""
    require(metadata['synthetic'] is True, 'QLIB_SYNTHETIC_STAGE_ONLY')
    projected = [{k: v for k, v in r.items() if k in data.DailyBar.model_fields} for r in rows]
    result = QlibResearchAdapter().run({'synthetic': True, 'source': metadata['source'], 'rows': projected,
                                      'session_dates': config.qlib_session_dates})
    q = result['qlib']
    params = {'alpha': q['selected_alpha'], 'mean': q['processor']['mean'], 'scale': q['processor']['scale'],
              'coefficients': q['coefficients'], 'intercept': q['intercept'], 'fitted_rows': result['comparison']['train_count']}
    candidates = [{'alpha': c['alpha'], 'validation': c['validation'], 'status': 'COMPLETED'} for c in q['candidates']]
    winner = next(c for c in candidates if c['alpha'] == q['selected_alpha'])
    state = {'framework': 'qlib', 'model_class': q['model_class'], 'estimator': 'ridge', 'fit_intercept': True,
             'include_valid': False, 'processor': q['processor'], 'source_rows_sha256': digest(rows),
             'adapter_input_sha256': result['identity']['input_sha256'],
             'normalized_rows_sha256': result['identity']['normalized_rows_sha256'],
             'adapter_identity': managed_identity(), 'comparison': result['comparison']}
    return {**winner, 'parameters': params}, candidates, state


def validate_artifact(model):
    require(isinstance(model, dict), 'QLIB_ARTIFACT_CONTAINER')
    require(model.get('implementation_version') == MANAGED_VERSION and model.get('model_type') == 'qlib_ridge', 'QLIB_ARTIFACT_VERSION')
    state = model.get('qlib_state', {})
    require(isinstance(state, dict) and isinstance(model.get('input'), dict)
            and isinstance(model.get('parameters'), dict) and isinstance(model.get('feature_order'), list)
            and isinstance(model.get('split_protocol'), dict), 'QLIB_ARTIFACT_CONTAINER')
    partitions = model['split_protocol'].get('partitions')
    require(isinstance(partitions, dict) and isinstance(partitions.get('train'), dict)
            and isinstance(state.get('processor'), dict), 'QLIB_ARTIFACT_CONTAINER')
    require(state.get('framework') == 'qlib' and state.get('model_class') == 'qlib.contrib.model.linear.LinearModel'
            and state.get('estimator') == 'ridge' and state.get('fit_intercept') is True
            and state.get('include_valid') is False and state.get('adapter_identity') == managed_identity(), 'QLIB_ARTIFACT_CONTRACT')
    require(model.get('input', {}).get('synthetic') is True and model.get('allowed_modes') == ['research'], 'QLIB_SYNTHETIC_STAGE_ONLY')
    params = model['parameters']; size = len(model['feature_order'])
    require(size == 3 and model['feature_order'] == ['momentum', 'volatility', 'volume_ratio'], 'QLIB_ARTIFACT_FEATURES')
    require(model.get('lookback') == 5 and model.get('horizon') == 1
            and type(params.get('alpha')) in (int, float) and params['alpha'] in (0.1, 1.0, 10.0)
            and type(params.get('fitted_rows')) is int and 12 <= params['fitted_rows'] <= MAX_ROWS,
            'QLIB_ARTIFACT_SCOPE')
    processor = state['processor']; train = partitions['train']
    require(processor.get('class') == 'qlib.data.dataset.processor.ZScoreNorm'
            and processor.get('fit_start') == train['feature_start'] and processor.get('fit_end') == train['feature_end'],
            'QLIB_ARTIFACT_FIT_RANGE')
    require(all(isinstance(params.get(k), list) and len(params[k]) == size and all(type(v) in (int, float) and math.isfinite(v) for v in params[k])
                for k in ('mean', 'scale', 'coefficients')) and all(v > 0 for v in params['scale'])
            and type(params.get('intercept')) in (int, float) and math.isfinite(params['intercept']), 'QLIB_ARTIFACT_PARAMETERS')
    require(params['mean'] == state['processor']['mean'] and params['scale'] == state['processor']['scale'], 'QLIB_ARTIFACT_PREPROCESSOR')


def predict_artifact(model, records):
    """Rehydrate only registered numeric JSON state; no pickle or user classes."""
    validate_artifact(model)
    if not records: return []
    import numpy as np
    import pandas as pd
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.loader import StaticDataLoader
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.data.dataset.processor import ZScoreNorm
    from qlib.contrib.model.linear import LinearModel
    params = model['parameters']; state = model['qlib_state']
    index = pd.MultiIndex.from_tuples([(pd.Timestamp(r['date']), r['symbol']) for r in records], names=['datetime', 'instrument'])
    columns = pd.MultiIndex.from_tuples([('feature', f) for f in model['feature_order']])
    frame = pd.DataFrame([r['x'] for r in records], index=index, columns=columns)
    processor = ZScoreNorm(state['processor']['fit_start'], state['processor']['fit_end'], fields_group='feature')
    processor.cols = columns; processor.mean_train = np.array(params['mean']); processor.std_train = np.array(params['scale'])
    handler = DataHandlerLP(data_loader=StaticDataLoader(config=frame.copy(deep=True)), infer_processors=[processor],
                            learn_processors=[], init_data=False)
    handler.setup_data(init_type=DataHandlerLP.IT_LS)
    dataset = DatasetH(handler, segments={'test': (records[0]['date'], records[-1]['date'])})
    fitted = LinearModel(estimator='ridge', alpha=params['alpha'], fit_intercept=True, include_valid=False)
    fitted.coef_ = np.array(params['coefficients']); fitted.intercept_ = params['intercept']
    return aligned_scores(fitted.predict(dataset, segment='test'), records)
