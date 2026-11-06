"""Versioned offline research assumptions, not a broker billing/settlement service."""
from decimal import Decimal, ROUND_HALF_UP
import re
from .core import digest

VERSION = 'cn_a_history_v1'
START = '2015-08-01'
END = '2026-11-06'  # Evidence review horizon, not a claim about future rules.
SOURCES = {
    'stamp_2008': 'https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/200809/t20080919_76432.htm',
    'stamp_2023': 'https://shanghai.chinatax.gov.cn/zcfw/zcfgk/yhs/202308/t468451.html',
    'transfer_2015': 'https://www.sse.com.cn/aboutus/mediacenter/hotandd/c/c_20150912_3988866.shtml',
    'transfer_2022': 'https://jrj.wuhan.gov.cn/ynzx_57/xwzx/202204/t20220429_1964160.shtml',
    'bundled_commission_case': 'https://www.csrc.gov.cn/csrc/c105938/c905d6f8c17234a5e8c17e41de0d05e8f/content.shtml',
}
RULES = (
    ('stamp_2008', '2008-09-19', '2023-08-28', 'stamp_tax', 'SELL', '0.001'),
    ('stamp_2023', '2023-08-28', None, 'stamp_tax', 'SELL', '0.0005'),
    ('transfer_2015', '2015-08-01', '2022-04-29', 'transfer_fee', 'BOTH', '0.00002'),
    ('transfer_2022', '2022-04-29', None, 'transfer_fee', 'BOTH', '0.00001'),
)

class HistoricalFees:
    def __init__(self, transfer_treatment='separate'):
        if transfer_treatment not in ('separate', 'included_in_commission'):
            raise ValueError('FEE_TRANSFER_TREATMENT_INVALID')
        self.transfer_treatment = transfer_treatment

    def validate(self, day, symbol):
        from datetime import date
        try:
            valid = date.fromisoformat(day).isoformat() == day
        except (TypeError, ValueError):
            valid = False
        if not valid or not START <= day <= END:
            raise ValueError('FEE_DATE_UNSUPPORTED')
        if not re.fullmatch(r'(SH\.(600|601|603|605)\d{3}|SZ\.(000|001|002|003)\d{3})', symbol):
            raise ValueError('FEE_MARKET_UNSUPPORTED')

    def rates(self, day, symbol):
        self.validate(day, symbol)
        return {kind: {'rule_id': ident, 'rate': rate} for ident, start, end, kind, side, rate in RULES
                if start <= day and (end is None or day < end)}

    def quote(self, day, symbol, side, notional, commission):
        if side not in ('BUY','SELL'):raise ValueError('FEE_SIDE_INVALID')
        if notional < 0 or commission < 0:raise ValueError('FEE_AMOUNT_INVALID')
        rules = self.rates(day, symbol)
        rounded = lambda value: value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        stamp = rounded(notional * Decimal(rules['stamp_tax']['rate'])) if side == 'SELL' else Decimal('0.00')
        transfer = rounded(notional * Decimal(rules['transfer_fee']['rate']))
        if self.transfer_treatment == 'included_in_commission' and commission < transfer:
            raise ValueError('FEE_BUNDLED_COMMISSION_TOO_SMALL')
        charged = transfer if self.transfer_treatment == 'separate' else Decimal('0.00')
        return stamp, charged, {
            'fee_model': VERSION, 'fee_trade_date': day,
            'stamp_tax_rule': rules['stamp_tax']['rule_id'], 'stamp_tax_rate': rules['stamp_tax']['rate'] if side == 'SELL' else '0',
            'transfer_fee_rule': rules['transfer_fee']['rule_id'], 'transfer_fee_rate': rules['transfer_fee']['rate'],
            'transfer_fee': format(transfer, '.2f'), 'transfer_fee_charged': format(charged, '.2f'),
            'transfer_fee_treatment': self.transfer_treatment,
        }

    def manifest(self):
        result = {'version': VERSION, 'coverage_from': START, 'coverage_through': END,
            'market': 'SH_SZ_MAINBOARD_DOMESTIC_A_SHARE', 'selection': 'execution_date_Asia_Shanghai',
            'transfer_fee_treatment': self.transfer_treatment,
            'commission': 'USER_CONFIGURED_ASSUMPTION_NOT_OFFICIAL_RATE',
            'rounding': 'ROUND_HALF_UP_TO_CNY_CENT_PER_SIMULATED_FILL_NOT_VERIFIED_BROKER_AGGREGATION',
            'rules': [dict(zip(('id','effective_from','effective_until_exclusive','kind','side','rate'), row)) for row in RULES],
            'sources': dict(SOURCES), 'reviewed_on': END,
            'source_notes': {'transfer_2022':'Wuhan government website republishes Financial News/China Financial News reporting that quotes ChinaClear notice; original issuer page not retrieved'},
        }
        return {**result, 'sha256': digest(result)}


def from_config(config):
    """Backward-compatible workbench selection; never silently pick a new model."""
    mode = config.get('fee_model', 'legacy_fixed_v1')
    treatment = config.get('transfer_fee_treatment', 'separate')
    if mode == 'legacy_fixed_v1':
        if treatment != 'separate':raise ValueError('FEE_CONFIG_CONFLICT')
        return None
    if mode != VERSION:raise ValueError('FEE_MODEL_INVALID')
    # Old schema retains this field. Only its canonical placeholder is accepted;
    # it never governs tax in the date-versioned model.
    if Decimal(config.get('stamp_tax', '0.0005')) != Decimal('0.0005'):
        raise ValueError('FEE_CONFIG_CONFLICT')
    return HistoricalFees(treatment)


def config_manifest(config):
    policy = from_config(config)
    if policy is not None:
        return policy.manifest()
    return {'version':'legacy_fixed_v1', 'commission':'USER_CONFIGURED_ASSUMPTION_NOT_OFFICIAL_RATE',
            'stamp_tax':config.get('stamp_tax'), 'transfer_fee':'NOT_MODELED'}
