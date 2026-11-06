"""Artificial license text only; registration never authenticates permission."""
import copy
import pytest
from apps.api.core import digest
from test_cont50_data_continuity import setup_source, post, ok, plan_run, accept_all
from apps.api.shadow_receipt_readiness import inspect_manual_receipts


def packet():
    return {'title':'人工许可测试样例','source_reference':'fixture://not-a-provider',
            'declared_holder':'Artificial test owner','declared_uses':'Test only; not an actual market license',
            'text':'人工合成材料，不是供应商许可。\n原件文本保留空白。 ',
            'retention_assertion':'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'}


def body(client):
    source, rows = setup_source(client)
    spec = {k:v for k,v in source['spec'].items() if k not in ('reference_sha256','converter_version')}
    spec.update(source_id='artificial-license-packet',mode='MANUAL_FILE',license_evidence=packet())
    return spec, rows


def test_packet_bound_to_immutable_source_and_real_ingestion(client, app):
    spec, rows = body(client)
    value = ok(post(client,'/data/source-versions',spec))
    receipt = value['license_evidence_receipt']
    assert receipt['text_sha256'] == digest(packet()['text'].encode())
    assert receipt['packet_sha256'] == digest(packet())
    assert receipt['recorded_at'] == value['created_at']
    assert receipt['review_status'] == 'NOT_REVIEWED' and receipt['authorization_status'] == 'UNVERIFIED'
    assert value['qualification'] == 'UNKNOWN' and value['provider_verified'] is False
    assert ok(post(client,'/data/source-versions',spec))['duplicate']
    changed = copy.deepcopy(spec); changed['license_evidence']['text'] += 'changed'
    assert post(client,'/data/source-versions',changed).status_code == 409
    changed['version'] = '2'
    newer = ok(post(client,'/data/source-versions',changed))
    assert newer['id'] != value['id']
    saved = client.get('/api/v1/data/source-versions/'+value['id']).json()
    assert saved['spec']['license_evidence'] == packet()
    run, contents, _ = plan_run(client,value,[rows]); pages = accept_all(client,run,contents)
    audit = inspect_manual_receipts(app.state.var_dir,run['id'],decision_at=pages[0]['received_at'])
    assert audit['binding_checks_passed'] and audit['real_shadow_start'] == 'BLOCKED'
    assert audit['real_data_authorization'] == 'UNVERIFIED' and audit['effective_day_increment'] == 0


@pytest.mark.parametrize('fault', ['approved','missing_consent','whitespace','oversize','missing_holder'])
def test_incomplete_or_forged_packet_rejected_before_storage(client, fault):
    spec, _ = body(client); p = spec['license_evidence']
    if fault == 'approved': p['review_status'] = 'APPROVED'
    if fault == 'missing_consent': del p['retention_assertion']
    if fault == 'whitespace': p['text'] = ' \n '
    if fault == 'oversize': p['text'] = '汉'*22000
    if fault == 'missing_holder': del p['declared_holder']
    before = client.get('/api/v1/data/source-versions').json()
    assert post(client,'/data/source-versions',spec).status_code == 422
    assert client.get('/api/v1/data/source-versions').json() == before


def test_only_existing_owner_permission_can_register_packet(client, app):
    spec, _ = body(client)
    client.headers['Authorization'] = 'Bearer '+app.state.tokens['researcher']
    assert post(client,'/data/source-versions',spec).status_code == 403
