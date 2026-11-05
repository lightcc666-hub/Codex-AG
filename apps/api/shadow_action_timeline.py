"""Immutable synthetic action timeline for per-decision paper selection.

Receipt times are explicitly fixture declarations, never authenticated provider
receipts. Revisions after an already-accounted stage require a new research run.
"""
import copy
from .shadow_action_readiness import select_action_versions, version_sha256
from .symbol_encoding import convert_symbol
from .portfolio_actions import CompanyAction, ActionVersion
from .portfolio_engine import aware
from fastapi import HTTPException
from pydantic import ValidationError


def require(ok,code):
    if not ok:raise HTTPException(422,{'code':code,'message':code})


def _select_timeline(timeline,base,*,decision_at,previous=None):
    require(type(timeline) is dict and set(timeline)=={'synthetic','declarations','terms'}
        and timeline['synthetic'] is True,'SHADOW_SYNTHETIC_ACTION_TIMELINE_REQUIRED')
    require(not base['actions'],'SHADOW_TIMELINE_REQUIRES_EMPTY_BASE_ACTIONS')
    declaration=timeline['declarations'];terms=timeline['terms']
    selection=select_action_versions(declaration,decision_at=decision_at)
    require(selection['contract_checks_passed'],'SHADOW_ACTION_TIMELINE_INVALID')
    expected={convert_symbol(c['symbol'],source_format='DOTTED_V1',target_format='COMPACT_V1') for c in base['coverage']}
    require(set(declaration['symbols'])==expected,'SHADOW_ACTION_TIMELINE_UNIVERSE')
    require(type(terms) is dict and len(terms)<=10000,'SHADOW_ACTION_TERMS_INVALID')
    by_hash={}
    used=set()
    for row in declaration['versions']:
        key=row['terms_sha256'];require(key in terms and version_sha256(terms[key])==key,'SHADOW_ACTION_TERMS_BINDING')
        term=CompanyAction.model_validate(terms[key])
        require(term.action_id==row['action_id'] and term.symbol==convert_symbol(row['symbol'],source_format='COMPACT_V1',target_format='DOTTED_V1')
            and term.ex_date.isoformat()==row['effective_date'] and term.source_version==base['source_version']
            and aware(term.available_at)==aware(row['available_at']),'SHADOW_ACTION_TERM_IDENTITY')
        used.add(key);by_hash[version_sha256(row)]=(row,term)
    require(used==set(terms),'SHADOW_ACTION_UNUSED_TERMS')
    chosen=[]
    for item in selection['selected_versions']:
        row,term=by_hash[item['version_sha256']]
        if item['status']=='CANCELLED':continue
        value=term.model_dump(mode='json')
        # Economic validity must use both publication and declared receipt time.
        value['available_at']=item['effective_available_at']
        chosen.append(value)
    current={**copy.deepcopy(base),'actions':chosen}
    ActionVersion.model_validate(current)
    if previous is not None:
        prior=previous.get('selected_action_version',base)
        old={a['action_id']:a for a in prior['actions']};new={a['action_id']:a for a in chosen}
        for key in old.keys()|new.keys():
            if old.get(key)==new.get(key):continue
            stages=[a[k] for a in (old.get(key),new.get(key)) if a for k in
                ('record_date','ex_date','pay_date','share_credit_date','tradable_date') if a.get(k)]
            require(not stages or min(stages)>previous['business_date'],'SHADOW_ACTION_REVISION_AFTER_ACCOUNTED_STAGE')
    return current,selection


def select_timeline(timeline,base,*,decision_at,previous=None):
    try:
        return _select_timeline(timeline,base,decision_at=decision_at,previous=previous)
    except (ValidationError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
        require(False,'SHADOW_ACTION_TIMELINE_MALFORMED')
