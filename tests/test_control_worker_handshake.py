import json,os,sys
from pathlib import Path
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.process_lifecycle import spawn_bound
ROOT=Path(__file__).resolve().parents[1]


def test_control_owner_and_child_data_owner_are_distinct(tmp_path):
    control=tmp_path/'control';runtime=tmp_path/'data';marker=tmp_path/'result.json'
    code="from apps.api.process_start_gate import await_start;from apps.api.workbench_writer import RuntimeWriter;import os,json;from pathlib import Path;b=await_start('api');w=RuntimeWriter(Path(os.environ['ASHARE_VAR_DIR']));Path(os.environ['PROBE_OUT']).write_text(json.dumps(b));w.close()"
    with RuntimeWriter(control), (tmp_path/'output').open('wb') as output:
        child,_=spawn_bound([sys.executable,'-c',code],cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'PROBE_OUT':str(marker)},output=output,evidence_dir=control,role='api',require_control=True)
        assert child.wait(timeout=10)==0,(tmp_path/'output').read_text()
        assert json.loads(marker.read_text())['control_session_sha256']
        with pytest.raises(Exception):RuntimeWriter(control)
    assert (runtime/'.workbench-writer.lock').exists()


def test_data_and_control_domain_overlap_rejected_before_spawn(tmp_path):
    with RuntimeWriter(tmp_path), (tmp_path/'output').open('wb') as output:
        with pytest.raises(RuntimeError,match='CONTROL_DOMAIN'):
            spawn_bound([],cwd=ROOT,env={'ASHARE_VAR_DIR':str(tmp_path)},output=output,evidence_dir=tmp_path,role='api',require_control=True)


def test_child_exit_before_ack_fails_and_is_reaped(tmp_path):
    control=tmp_path/'control'
    with RuntimeWriter(control), (tmp_path/'output').open('wb') as output:
        with pytest.raises((RuntimeError,OSError)):
            spawn_bound([sys.executable,'-c','pass'],cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'data')},output=output,evidence_dir=control,role='worker',require_control=True)
    assert not (tmp_path/'data').exists()
