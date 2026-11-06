"""Independent bounded layout checks; synthetic files only, no processes or DB opens."""
import hashlib
import os
import pytest
from scripts import release_recovery_facts as facts
from scripts.application_releases import ReleaseError


def test_marker_excluded_but_history_retains_content_digest(tmp_path):
    (tmp_path/'.workbench-writer.lock').touch()
    history=tmp_path/'release-worker-history';history.mkdir();receipt=history/'synthetic.json'
    receipt.write_bytes(b'{"synthetic":1}')
    budget=facts.Budget();dbs,assets,excluded=facts._layout(tmp_path,budget)
    assert dbs==[] and excluded==['.workbench-writer.lock']
    assert assets=={'release-worker-history/synthetic.json':hashlib.sha256(receipt.read_bytes()).hexdigest()}
    assert budget.files==2
    receipt.write_bytes(b'{"synthetic":2}')
    assert facts._layout(tmp_path,facts.Budget())[1]!=assets


@pytest.mark.parametrize('kind',['symlink','hardlink'])
@pytest.mark.parametrize('entry',['.workbench-writer.lock','release-worker-history/receipt.json'])
def test_new_entries_still_reject_links(tmp_path,kind,entry):
    root=tmp_path/'runtime';root.mkdir();target=tmp_path/'target';target.write_bytes(b'synthetic')
    path=root/entry;path.parent.mkdir(exist_ok=True)
    if kind=='symlink':path.symlink_to(target)
    else:os.link(target,path)
    with pytest.raises(ReleaseError) as error:facts._layout(root,facts.Budget())
    assert error.value.code=='RECOVERY_UNSAFE_PATH'


def test_unknown_root_entry_is_still_rejected(tmp_path):
    (tmp_path/'.workbench-writer.lock').touch();(tmp_path/'unclassified').write_bytes(b'synthetic')
    with pytest.raises(ReleaseError) as error:facts._layout(tmp_path,facts.Budget())
    assert error.value.code=='RECOVERY_UNKNOWN_ROOT_ENTRY'
