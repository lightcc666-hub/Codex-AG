import json,hashlib,sys
from pathlib import Path
from decimal import Decimal as D
from apps.api.research_metrics import evaluate_research_metrics
e={"status":"EXACT","strict_drawdown_eligible":True,"unit_nav_points":[{"date":d,"daily_return":r} for d,r in zip(("2024-01-05","2024-01-08","2024-01-09"),(".1","-.1","0"))]}
s={"frequency":"DAILY_SESSION","periods_per_year":3,"annualization_method":"GEOMETRIC_PERIOD_COUNT","volatility_scaling":"SQRT_PERIODS","minimum_observations":3}
r=evaluate_research_metrics(e,s,e["unit_nav_points"])
assert D(r["metrics"]["annualized_return"]["value"])==D("-.01")
assert D(r["metrics"]["sample_volatility"]["value"])==D(".1")
assert r["metrics"]["information_ratio"]["reason"]=="ZERO_DENOMINATOR"
p=Path("micro-result.json")
p.write_text(json.dumps(r,sort_keys=True))
Path("micro-result.sha256").write_text(hashlib.sha256(p.read_bytes()).hexdigest())
print("synthetic three-session calculation and persisted result",p.resolve())
