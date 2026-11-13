"""Actual installed Qlib components; never substitutes models or factor values."""
import json
import os
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/verify_qlib_components.py'


def command(output):
    return [sys.executable, '-B', str(SCRIPT), '--output', str(output)]


def test_official_alpha158_and_lightgbm_actual_provider_fit_predict(tmp_path):
    output = tmp_path / 'official-components'
    result = subprocess.run(command(output), cwd=tmp_path, capture_output=True, text=True, timeout=120,
                            env={**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
    (tmp_path / 'components-process.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = json.loads((output / 'result.json').read_text())
    assert actual['alpha158']['status'] == 'OFFICIAL_HANDLER_PROVIDER_ACTUAL_PASS'
    assert actual['alpha158']['shape'] == [540, 158]
    assert len(set(actual['alpha158']['columns'])) == 158
    assert actual['alpha158']['raw_missing_values'] > 0
    assert actual['alpha158']['mature_missing_values'] == 0
    assert actual['alpha158']['missing_vwap_preserved']
    assert actual['future_test_changes_same_trained_model']
    assert actual['lightgbm']['counts'] == {'train': 174, 'valid': 60, 'inference': 102, 'unknown_label_inference': 6}
    assert actual['lightgbm']['learning_key'] == 'DK_L'
    assert actual['lightgbm']['prediction_key'] == 'DK_I'
    assert len(actual['lightgbm']['prediction']) == 102
    segments = actual['lightgbm']['segments']
    assert segments['train'][1] < actual['split']['train_labels_end'] < segments['valid'][0]
    assert segments['valid'][1] < actual['split']['valid_labels_end'] < segments['test'][0]
    assert not actual['boundaries']['app_imported']
    assert not actual['boundaries']['published']
    assert actual['boundaries']['real_forward_days'] == 0
    assert actual['boundaries']['broker_calls'] == 0
    assert not (output / 'unused-app-var').exists()


def test_component_tool_refuses_existing_output_without_overwrite(tmp_path):
    target = tmp_path / 'existing'; target.mkdir()
    sentinel = target / 'original.txt'; sentinel.write_text('preserve')
    result = subprocess.run(command(target), cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0 and 'NEW_ABSOLUTE_OUTPUT_REQUIRED' in result.stderr
    assert sentinel.read_text() == 'preserve'
    assert sorted(p.name for p in target.iterdir()) == ['original.txt']


def test_component_tool_refuses_non_private_output_before_import(tmp_path):
    result = subprocess.run(command(Path('/workspace/forbidden-component-output')), cwd=tmp_path,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode != 0 and 'TEMP_OUTPUT_REQUIRED' in result.stderr
    assert not Path('/workspace/forbidden-component-output').exists()
