"""Self-authored older weekday fixtures; never shift server clocks or gates.

Keep the same synthetic final session as the 500-history fixture and extend
only the generated past. Weekdays are an invented calendar, not exchange facts.
"""
import argparse
from datetime import date,timedelta
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('boundary_probe',HERE/'probe.py')
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)
original_module=probe.module


def with_older_fixture(name,path):
    value=original_module(name,path)
    if name!='fresh_scale':return value
    generated=value.generated
    def older(original,symbols,history,rotating):
        payload=generated(original,symbols,history,rotating).model_dump(mode='json')
        base=generated(original,symbols,500,rotating)
        end=max(str(row.date) for row in base.rows)
        days=[];current=date.fromisoformat(end)
        while len(days)<history+60:
            if current.weekday()<5:days.append(current.isoformat())
            current-=timedelta(days=1)
        days.reverse();before=sorted({r['date'] for r in payload['rows']})
        assert len(before)==len(days)
        mapping=dict(zip(before,days))
        for row in payload['rows']:
            day=mapping[row['date']];row['date']=day
            for key in ('available_at','event_time'):
                if row.get(key) is not None:row[key]=day+row[key][10:]
        payload.update(name='SELF_AUTHORED_OLDER_HISTORY_BOUNDARY',source='SELF_AUTHORED_OLDER_WEEKDAYS_NOT_EXCHANGE_CALENDAR')
        assert max(r['date'] for r in payload['rows'])==end and payload['synthetic'] is True
        return value.DatasetImport.model_validate(payload)
    value.generated=older;return value


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--history',type=int,choices=(750,1000),required=True);args=parser.parse_args()
    probe.module=with_older_fixture
    probe.run(args.output,args.history,60)
