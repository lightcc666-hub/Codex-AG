"""Explicitly disabled gateway boundary; no SDK or broker credentials."""
from packages.domain.contracts import DisabledBrokerAdapter
adapter=DisabledBrokerAdapter()
if __name__=='__main__':
    raise SystemExit('券商网关未接入且实盘关闭。缺少SDK、账户权限、规则核验及独立准入证据。')
