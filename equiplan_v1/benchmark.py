"""Re-run the synthetic benchmark. Output full objective evidence, no real data."""
import argparse
import json
import platform
from pathlib import Path
from statistics import median

import ortools

from . import VERSION
from .fixtures import legacy_snapshot, scenario, tiny
from .solver import solve


def run(budget,seeds):
    records=[]
    for name,seed,snapshot,policy in [('legacy',42,legacy_snapshot(),'balanced')]+[("extended",seed,scenario(seed),'balanced') for seed in seeds]:
        result=solve(snapshot,policy,budget)
        row={k:v for k,v in result.items() if k not in ('allocations','option_explanations')}
        row.update(dataset=name,seed=seed,student_count=len(snapshot.students),option_count=len(snapshot.options))
        records.append(row)
        print(f'{name} seed={seed} {result["status"]} {result["seconds"]:.3f}s allocations={result["metrics"]["allocations"]} coverage={result["metrics"]["min_coverage_bp"]/100:.2f}% travel={result["metrics"]["travel_minutes"]}',flush=True)
        if name=='legacy':representative=result
    return {'engine_version':VERSION,'ortools_version':ortools.__version__,'python_version':platform.python_version(),'platform':platform.platform(),'budget_s':budget,'records':records,'legacy_example':representative,
            'summary':{'runs':len(records),'proven':sum(r['status']=='PROVEN' for r in records),'partial':sum(r['status']=='PARTIAL' for r in records),'runs_with_violations':sum(bool(r['violations']) for r in records),'median_seconds':median(r['seconds'] for r in records)}}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--budget',type=float,default=10);p.add_argument('--seeds',type=int,default=10);p.add_argument('--output',type=Path,default=Path('benchmark_v1.json'));p.add_argument('--sample',type=Path,default=Path('sample_request.json'));args=p.parse_args()
    args.output.write_text(json.dumps(run(args.budget,range(1,args.seeds+1)),indent=2)+'\n')
    args.sample.write_text(json.dumps({'expected_revision':0,'snapshot':tiny(42).model_dump(mode='json')},indent=2)+'\n')
