"""Read-only preparation overview; no approval, execution or day credit."""
import json

from fastapi import APIRouter, HTTPException, Request

from . import paper_forward as paper, paper_license_review as reviews, paper_virtual as virtual
from .admission import coordinated_mutation
from .core import database

router = APIRouter()


@router.get('/paper-forward-plans/{plan_id}/workbench')
@coordinated_mutation
def workbench(plan_id: str, request: Request):
    """Serialize with supported local mutations, not hostile filesystem writers.

    Recheck material governance on every GET. Stored checks/results remain
    historical. Verify the complete ledger prefix but return only each latest
    cumulative report, avoiding repeated copies of its history.
    """
    var = request.app.state.var_dir
    with database(var) as c:
        paper.prepared_store(c)
        virtual.schema(c)  # A read must never initialize or repair an old store.
        count, size = paper.storage_usage(c)
        if count > paper.MAX_RECORDS or size > paper.MAX_TOTAL_BYTES:
            paper.fail('PAPER_WORKBENCH_CAPACITY', '记录超过既有限额，汇总未展示；未截断或删除证据')
        plan = paper.read(c, plan_id, 'PLAN')
        records = [paper.read(c, r[0]) for r in c.execute(
            'SELECT id FROM paper_forward_preparations WHERE parent_id=? ORDER BY created_at,id', (plan_id,))]
        try:
            material = paper.bound_materials(var, plan)
            preparation = {**paper.assessment(plan['content']['spec'], material, plan_id),
                           'material_binding_status': 'MATCHED'}
        except HTTPException as exc:
            code = exc.detail.get('code', 'PAPER_MATERIALS_UNAVAILABLE') if isinstance(exc.detail, dict) else 'PAPER_MATERIALS_UNAVAILABLE'
            preparation = {'plan_id': plan_id, 'checked_at': paper.clock(), 'status': 'BLOCKED',
                'material_binding_status': 'BLOCKED', 'issues': [
                    {'code': code, 'action': '材料无法通过当前核验；保留历史记录，补充或重新登记材料后创建新准备版本'},
                    {'code': 'REAL_PAPER_RUNTIME_NOT_ENABLED', 'action': '真实运行尚未启用；材料登记、历史演练与工程通过均不能授予准入'}],
                **paper.BOUNDARIES}
        review_items = [reviews.current_view(var, plan, r, reviews.withdrawal(c, plan_id, r['id']), 'LOCAL_PAPER_DAILY')
                        for r in records if r['kind'] == 'LICENSE_REVIEW']
        simulations = []
        for row in c.execute("SELECT id FROM paper_virtual_records WHERE plan_id=? AND kind='SESSION' ORDER BY created_at,id", (plan_id,)):
            session, days = virtual.history(c, plan_id, row[0])
            simulations.append({'session': session, 'day_count': len(days), 'latest': days[-1] if days else None})
        response = {'schema': 'paper-workbench-v1', 'checked_at': paper.clock(), 'plan': plan,
            'preparation': preparation,
            'checks': [r for r in records if r['kind'] == 'CHECK'],
            'daily_checks': [r for r in records if r['kind'] == 'DAILY_CHECK'],
            'license_reviews': {'items': review_items, 'automatic_selection': False, **reviews.BOUNDARY},
            'rehearsals': [r for r in records if r['kind'] == 'REHEARSAL'], 'simulations': simulations,
            'read_only': True, 'daily_checks_are_historical': True, 'results_are_synthetic_only': True,
            'snapshot_scope': 'SUPPORTED_LOCAL_MUTATIONS_SERIALIZED_NOT_FILESYSTEM_SNAPSHOT',
            'storage': {'records': count, 'content_bytes': size, 'max_records': paper.MAX_RECORDS,
                        'max_content_bytes': paper.MAX_TOTAL_BYTES}, **paper.BOUNDARIES}
        # Output envelope has its own bound; no change to existing storage caps.
        # Reject rather than truncate any audit record or cumulative report.
        if len(json.dumps(response, ensure_ascii=True, allow_nan=False).encode('ascii')) > 2 * paper.MAX_TOTAL_BYTES:
            paper.fail('PAPER_WORKBENCH_RESPONSE_LIMIT', '汇总响应超过有界大小，未展示不完整结果；请使用已有单项查询')
        return response
