"""Exact CP-SAT model, bounded multi-stage optimization and option explanations."""
from collections import Counter, defaultdict
from itertools import combinations, product
from time import perf_counter
from math import isfinite

from ortools.sat.python import cp_model
from ortools.graph.python import max_flow, min_cost_flow

from . import VERSION
from .domain import POLICIES, audit, check, denominators, metrics, overlap, resource_conflict, route_table


class Compiled:
    """Compress only genuinely equivalent students; expand to individual IDs.

    A pattern assigns one identical student to a compatible set of sessions.
    Integer pattern counts cannot exceed group size. If the candidate set is
    wide, use an individual binary formulation instead of exponential patterns.
    """
    def __init__(self,snapshot):
        self.snapshot=snapshot;self.model=cp_model.CpModel();self.variables=[]
        self.students=sorted(snapshot.students,key=lambda s:s.id);self.options=sorted(snapshot.options,key=lambda o:o.id)
        self.om={o.id:o for o in self.options}; self.routes=route_table(snapshot)
        self.reasons={o.id:Counter() for o in self.options};self.feasible={}; groups=defaultdict(list)
        for s in self.students:
            fp=[]
            for o in self.options:
                reason,f=check(s,o,self.routes); self.reasons[o.id][reason]+=1
                if f: fp.append(f)
            self.feasible[s.id]=tuple(fp)
            if fp: groups[s.institution,tuple(fp)].append(s.id)
        self.y={o.id:self.var(0,int(o.enabled and o.capacity>0),f'y_{o.id}') for o in self.options}
        self.alloc_terms=defaultdict(list);self.coverage=defaultdict(list);self.count=[];self.travel=[];self.local=[];self.unique=[]
        self.patterns=[];self.x={};self.u={};self.group_count=len(groups)
        # Safe upper bound on pattern enumeration; direct formulation is exact too.
        self.formulation='group_patterns' if all(len(fp)<=8 for _,fp in groups) and sum(2**len(fp)-1 for _,fp in groups)<=40000 else 'individual'
        if self.formulation=='group_patterns':
            for (institution,fp), ids in sorted(groups.items()): self.add_group(institution,fp,ids)
        else:
            for s in self.students: self.add_individual(s,self.feasible[s.id])
        for event in sorted({o.event for o in self.options}):
            self.model.add(sum(self.y[o.id] for o in self.options if o.event==event)<=1)
        for o in self.options:
            total=sum(self.alloc_terms[o.id]);self.model.add(total<=o.capacity*self.y[o.id]);self.model.add(total>=self.y[o.id])
        for a,b in combinations(self.options,2):
            if resource_conflict(a,b): self.model.add(self.y[a.id]+self.y[b.id]<=1)
        self.q=self.var(0,10000,'min_coverage_bp');ns=denominators(snapshot)
        if not ns:self.model.add(self.q==0)
        for inst,n in ns.items():self.model.add(10000*sum(self.coverage[inst])>=n*self.q)
        self.objectives={'allocations':sum(self.count),'min_coverage_bp':self.q,'local_count':sum(self.local),'travel_minutes':sum(self.travel),'unique_students':sum(self.unique)}

    def var(self,lo,hi,name):
        v=self.model.new_int_var(lo,hi,name);self.variables.append(v);return v

    def compatible(self,pattern):
        return len({self.om[f[0]].event for f in pattern})==len(pattern) and not any(overlap(a[1:3],b[1:3]) for a,b in combinations(pattern,2))

    def add_group(self,inst,fp,ids):
        gid=len(self.patterns); patterns=[]
        for size in range(1,len(fp)+1):
            for pattern in combinations(fp,size):
                if not self.compatible(pattern):continue
                oids=tuple(f[0] for f in pattern);v=self.var(0,len(ids),f'z_{gid}_{len(patterns)}')
                patterns.append((oids,v));self.count.append(size*v);self.travel.append(sum(f[3] for f in pattern)*v);self.local.append(sum(f[4] for f in pattern)*v)
                self.unique.append(v);self.coverage[inst].append(v)
                for oid in oids:self.alloc_terms[oid].append(v)
        self.model.add(sum(v for _,v in patterns)<=len(ids));self.patterns.append((tuple(ids),patterns))

    def add_individual(self,s,fp):
        if not fp:return
        xs=[]
        for f in fp:
            oid=f[0];v=self.var(0,1,f'x_{s.id}_{oid}');self.x[s.id,oid]=v;xs.append(v);self.alloc_terms[oid].append(v)
            self.count.append(v);self.travel.append(f[3]*v);self.local.append(f[4]*v)
        for a,b in combinations(fp,2):
            if not self.compatible((a,b)):self.model.add(self.x[s.id,a[0]]+self.x[s.id,b[0]]<=1)
        u=self.var(0,1,f'u_{s.id}');self.u[s.id]=u;self.model.add(sum(xs)>=u);self.model.add(sum(xs)<=len(xs)*u)
        self.unique.append(u);self.coverage[s.institution].append(u)

    def extract(self,solver):
        chosen=sorted(o for o,v in self.y.items() if solver.value(v))
        assignments=[]
        if self.formulation=='group_patterns':
            for ids,patterns in self.patterns:
                cursor=0
                for oids,v in patterns:
                    count=solver.value(v)
                    for sid in ids[cursor:cursor+count]:assignments.extend((sid,oid) for oid in oids)
                    cursor+=count
        else: assignments=[p for p,v in self.x.items() if solver.value(v)]
        return chosen,sorted(assignments)

    def hint_assignments(self,chosen,assignments):
        self.model.clear_hints();by=defaultdict(list)
        for sid,oid in assignments:by[sid].append(oid)
        for oid,v in self.y.items():self.model.add_hint(v,int(oid in chosen))
        if self.formulation=='group_patterns':
            for ids,patterns in self.patterns:
                counts=Counter(tuple(sorted(by[sid])) for sid in ids if by[sid])
                for oids,v in patterns:self.model.add_hint(v,counts[oids])
        else:
            for (sid,oid),v in self.x.items():self.model.add_hint(v,int(oid in by[sid]))
            for sid,v in self.u.items():self.model.add_hint(v,int(bool(by[sid])))
        self.model.add_hint(self.q,metrics(self.snapshot,chosen,assignments)['min_coverage_bp'])

    def augment(self,chosen,assignments):
        """Greedy additional feasible seats without displacing the quota witness."""
        by=defaultdict(list);counts=Counter();fps={sid:{f[0]:f for f in fp} for sid,fp in self.feasible.items()}
        for sid,oid in assignments:by[sid].append(oid);counts[oid]+=1
        result=list(assignments)
        for prefer_unique in (True,False):
            for oid in sorted(chosen):
                for sid in sorted(fps,key=lambda sid:(fps[sid].get(oid,(None,0,0,0,0))[3],sid)):
                    if counts[oid]>=self.om[oid].capacity:break
                    f=fps[sid].get(oid)
                    if not f or oid in by[sid] or (prefer_unique and by[sid]):continue
                    if any(not self.compatible((f,fps[sid][other])) for other in by[sid]):continue
                    by[sid].append(oid);counts[oid]+=1;result.append((sid,oid))
        return sorted(o for o in chosen if counts[o]),sorted(result)

    def explain(self,chosen,allocations):
        counts=Counter(oid for _,oid in allocations);selected=set(chosen);rows=[]
        for o in self.options:
            rc=self.reasons[o.id];feasible=rc['feasible'];conflicts=[v for v in chosen if v!=o.id and resource_conflict(o,self.om[v])];alternatives=[v for v in chosen if v!=o.id and self.om[v].event==o.event]
            if o.id in selected: state='selected';reason='included_in_schedule'
            elif not o.enabled: state='excluded';reason='option_disabled'
            elif o.capacity==0: state='excluded';reason='zero_capacity'
            elif not feasible: state='excluded';reason='no_individually_feasible_students'
            elif alternatives: state='not_selected';reason='other_option_selected_for_event'
            elif conflicts: state='not_selected';reason='resource_conflict_with_selected_option'
            else: state='not_selected';reason='not_in_returned_schedule'
            rows.append({'option_id':o.id,'event_id':o.event,'state':state,'reason':reason,'feasible_students':feasible,'allocated':counts[o.id],
                         'capacity':o.capacity,'remaining_capacity':o.capacity-counts[o.id] if o.id in selected else None,
                         'filter_counts':dict(sorted(rc.items())),'selected_alternatives':alternatives,'conflicts_with':conflicts})
        return rows

    def coverage_upper_bound(self,floor,deadline,force_option=None):
        """Exact upper bound ignoring repeat allocations: each reached student
        needs at least one feasible seat. Enumerate small resource-feasible
        portfolios, then use max-flow to test institutional coverage quotas.
        No bound is returned if enumeration cannot finish within its budget.
        """
        ns=denominators(self.snapshot)
        if not ns:return 0,None,None
        events=defaultdict(list)
        for o in self.options:
            if o.enabled and o.capacity>0:events[o.event].append(o.id)
        nportfolio=1
        for lst in events.values():nportfolio*=1+len(lst)
        if nportfolio>256:return None,None,None
        sm={s.id:s for s in self.students}
        distinct_groups=Counter((sm[sid].institution,tuple(f[0] for f in fp)) for sid,fp in self.feasible.items() if fp)
        # Min coverage is attained at one of these integer basis-point levels.
        values=sorted({10000*k//n for n in ns.values() for k in range(n+1)})
        best=0;witness=None;admissible=[];institutions=sorted(ns);inst_nodes={i:k+2 for k,i in enumerate(institutions)}
        for choices in product(*[[None]+lst for _,lst in sorted(events.items())]):
            if perf_counter()>=deadline:return None,None,None
            chosen=tuple(o for o in choices if o is not None)
            if force_option and force_option not in chosen:continue
            capacity=sum(self.om[o].capacity for o in chosen)
            if capacity<floor or any(resource_conflict(self.om[a],self.om[b]) for a,b in combinations(chosen,2)):continue
            chosen_set=set(chosen);entries=Counter()
            for (i,fp),n in distinct_groups.items():
                applicable=tuple(o for o in fp if o in chosen_set)
                if applicable:entries[i,applicable]+=n
            available=Counter()
            for (i,_),n in entries.items():available[i]+=n
            ub=min(10000*capacity//sum(ns.values()),*(10000*available[i]//n for i,n in ns.items()),10000)
            if ub<best:continue
            candidates=[x for x in values if best<x<=ub]
            option_nodes={o:k+2+len(inst_nodes) for k,o in enumerate(chosen)}
            group_start=2+len(inst_nodes)+len(option_nodes)

            def possible(q):
                flow=max_flow.SimpleMaxFlow();required=0
                for i,n in ns.items():
                    quota=(q*n+9999)//10000;required+=quota
                    flow.add_arc_with_capacity(0,inst_nodes[i],quota)
                if required>capacity:return None
                edges=[]
                for j,((i,oids),n) in enumerate(sorted(entries.items())):
                    node=group_start+j;flow.add_arc_with_capacity(inst_nodes[i],node,n)
                    for o in oids:edges.append((i,oids,o,flow.add_arc_with_capacity(node,option_nodes[o],n)))
                for o,node in option_nodes.items():flow.add_arc_with_capacity(node,1,self.om[o].capacity)
                status=flow.solve(0,1)
                if status!=flow.OPTIMAL:raise RuntimeError('coverage bound max-flow failed')
                if flow.optimal_flow()!=required:return None
                counts=defaultdict(list)
                for i,oids,o,edge in edges:
                    if flow.flow(edge):counts[i,oids].append((o,flow.flow(edge)))
                return counts

            lo,hi=0,len(candidates)-1
            while lo<=hi:
                if perf_counter()>=deadline:return None,None,None
                mid=(lo+hi)//2;q=candidates[mid]
                flows=possible(q)
                if flows is not None:
                    best=q;lo=mid+1;admissible=[]
                    ids=defaultdict(list)
                    for sid,fp in sorted(self.feasible.items()):
                        key=(sm[sid].institution,tuple(f[0] for f in fp if f[0] in chosen_set))
                        if key in flows:ids[key].append(sid)
                    allocations=[]
                    for key,assign in flows.items():
                        cursor=0
                        for oid,count in assign:
                            allocations.extend((sid,oid) for sid in ids[key][cursor:cursor+count]);cursor+=count
                    witness=(chosen,allocations)
                else:hi=mid-1
            if best==0 or possible(best) is not None:admissible.append(chosen)
        return best,witness,admissible

    def travel_bound(self,portfolios,allocation_count,q,deadline,force_option=None):
        """Relax coverage to allocation quotas and ignore student clashes for
        a valid lower bound. A second distinct-student flow gives a feasible
        incumbent; matching costs certify exact optimality without search."""
        ns=denominators(self.snapshot);quota={i:(n*q+9999)//10000 for i,n in ns.items()}
        groups=defaultdict(list)
        for s in self.students:
            fp=tuple((f[0],f[3]) for f in self.feasible[s.id])
            if fp:groups[s.institution,fp].append(s.id)
        insts=sorted(ns);inodes={i:j+2 for j,i in enumerate(insts)}
        lower=None;best=None;witness=None
        for portfolio in portfolios:
            if perf_counter()>=deadline:return None,witness
            if sum(self.om[o].capacity for o in portfolio)<allocation_count:continue
            onodes={o:j+2+len(insts) for j,o in enumerate(portfolio)}
            for unique in (False,True):
                flow=min_cost_flow.SimpleMinCostFlow();edges=[];start=2+len(insts)+len(onodes)
                flow.set_node_supply(0,allocation_count-sum(quota.values()));flow.set_node_supply(1,-allocation_count)
                for i,node in inodes.items():
                    flow.set_node_supply(node,quota[i]);flow.add_arc_with_capacity_and_unit_cost(0,node,allocation_count,0)
                for j,((i,fp),ids) in enumerate(sorted(groups.items())):
                    choices=[(o,cost) for o,cost in fp if o in onodes]
                    if not choices:continue
                    node=start+j;flow.add_arc_with_capacity_and_unit_cost(inodes[i],node,len(ids)*(1 if unique else len(choices)),0)
                    for o,cost in choices:edges.append((ids,o,flow.add_arc_with_capacity_and_unit_cost(node,onodes[o],len(ids),cost)))
                for o,node in onodes.items():flow.add_arc_with_capacity_and_unit_cost(node,1,self.om[o].capacity,0)
                if flow.solve()!=flow.OPTIMAL:
                    if not unique:break
                    continue
                cost=flow.optimal_cost()
                if not unique:lower=cost if lower is None else min(lower,cost)
                elif best is None or cost<best:
                    cursor=defaultdict(int);assign=[]
                    for ids,o,edge in edges:
                        n=flow.flow(edge);key=tuple(ids);assign.extend((sid,o) for sid in ids[cursor[key]:cursor[key]+n]);cursor[key]+=n
                    chosen=sorted({o for _,o in assign})
                    if (force_option is None or force_option in chosen) and not audit(self.snapshot,chosen,assign):best=cost;witness=(chosen,sorted(assign))
        return lower,witness


def solve(snapshot,policy='balanced',time_budget_s=10.0,*,force_option=None,reference_max=None):
    """Total elapsed budget for model + sequential stages. Partial is never optimal.

    reference_max is accepted only for a forced-option counterfactual, where it
    preserves the original schedule's proven floor rather than relaxing it.
    """
    if policy not in POLICIES:raise ValueError('unknown policy')
    if not isinstance(time_budget_s,(int,float)) or not isfinite(time_budget_s) or not 0<=time_budget_s<=60:raise ValueError('budget must be 0..60 seconds')
    if force_option is not None and (reference_max is None or reference_max<0 or force_option not in {o.id for o in snapshot.options}):raise ValueError('counterfactual needs a known option and reference maximum')
    if force_option is None and reference_max is not None:raise ValueError('reference maximum only allowed with counterfactual')
    start=perf_counter();digest=snapshot.digest();m=Compiled(snapshot);built=perf_counter()-start
    proofs=[];incumbent=None;maximum=reference_max;floor=None;status='TIMED_OUT';proven=False;fairness_bound=None
    expr=m.objectives;forced_max=None
    if force_option is not None:
        m.model.add(m.y[force_option]==1)
        floor=(95*reference_max+99)//100 if policy=='balanced' else reference_max
        m.model.add(expr['allocations']>=floor)

    def stage(name,sense,known_bound=None):
        nonlocal incumbent
        if incumbent is not None and known_bound is not None:
            value=metrics(snapshot,*incumbent)[name]
            if value==known_bound:
                proofs.append({'stage':name,'sense':sense,'status':'OPTIMAL','value':value,'bound':known_bound,'proof_kind':'analytical_bound','solver_seconds':0.0});return 'OPTIMAL',value
        remaining=time_budget_s-(perf_counter()-start)
        if remaining<=0:
            proofs.append({'stage':name,'status':'BUDGET_EXHAUSTED','value':None,'bound':None});return 'BUDGET_EXHAUSTED',None
        objective=expr[name]
        if sense=='max':m.model.maximize(objective)
        else:m.model.minimize(objective)
        ss=cp_model.CpSolver();ss.parameters.max_time_in_seconds=remaining;ss.parameters.num_search_workers=4;ss.parameters.random_seed=42
        st=ss.solve(m.model);name_status=ss.status_name(st);value=None;bound=None
        if st==cp_model.MODEL_INVALID:raise RuntimeError('CP-SAT rejected model')
        if st in (cp_model.OPTIMAL,cp_model.FEASIBLE):
            value=int(ss.value(objective));bound=float(ss.best_objective_bound);candidate=m.extract(ss)
            prior=metrics(snapshot,*incumbent)[name] if incumbent is not None else None
            actual=metrics(snapshot,*candidate)[name]
            if st==cp_model.OPTIMAL or prior is None or (actual>=prior if sense=='max' else actual<=prior):incumbent=candidate
            else:value=prior
            m.hint_assignments(*incumbent)
        proofs.append({'stage':name,'sense':sense,'status':name_status,'value':value,'bound':bound,'solver_seconds':round(ss.wall_time,6)})
        return name_status,value

    st,val=stage('allocations','max')
    if st=='OPTIMAL':
        if force_option is None:
            maximum=val;floor=(95*maximum+99)//100 if policy=='balanced' else maximum
        else:forced_max=val
        if val==0:
            status='NO_FEASIBLE';proven=True
        else:
            m.model.add(expr['allocations']>=floor);m.model.add(expr['allocations']<=val)
            if policy=='balanced':
                remaining=time_budget_s-(perf_counter()-start)
                fairness_bound,witness,admissible=m.coverage_upper_bound(floor,perf_counter()+max(0,min(1.5,remaining*.20)),force_option)
                if fairness_bound is not None:m.model.add(m.q<=fairness_bound)
                if witness:
                    candidate=m.augment(*witness)
                    if len(candidate[1])>=floor and (force_option is None or force_option in candidate[0]) and not audit(snapshot,*candidate):
                        if metrics(snapshot,*candidate)['min_coverage_bp']>=metrics(snapshot,*incumbent)['min_coverage_bp']:
                            incumbent=candidate;m.hint_assignments(*candidate)
                phases=[('min_coverage_bp','max'),('allocations','max'),('travel_minutes','min'),('unique_students','max')]
            elif policy=='local_first':phases=[('local_count','max'),('travel_minutes','min'),('unique_students','max')]
            elif policy=='min_travel':phases=[('travel_minutes','min'),('unique_students','max')]
            else:phases=[('unique_students','max')]
            fixed_q=None;fixed_alloc=None
            for objective,sense in phases:
                bound={'min_coverage_bp':fairness_bound,'allocations':val,'travel_minutes':0,'local_count':val,'unique_students':len(incumbent[1])}.get(objective)
                if objective=='travel_minutes' and policy=='balanced' and fixed_q==fairness_bound and admissible is not None:
                    remaining=time_budget_s-(perf_counter()-start)
                    lb,candidate=m.travel_bound(admissible,fixed_alloc,fixed_q,perf_counter()+max(0,min(1.5,remaining*.3)),force_option)
                    if lb is not None:bound=lb;m.model.add(expr['travel_minutes']>=lb)
                    if candidate and metrics(snapshot,*candidate)['travel_minutes']<=metrics(snapshot,*incumbent)['travel_minutes']:
                        incumbent=candidate;m.hint_assignments(*candidate)
                st,v=stage(objective,sense,bound)
                if st!='OPTIMAL':break
                m.model.add(expr[objective]==v)
                if objective=='min_coverage_bp':fixed_q=v
                if objective=='allocations':fixed_alloc=v
                if objective=='min_coverage_bp' and v==fairness_bound and admissible is not None:
                    # Every feasible schedule reaching the certified quota has a
                    # portfolio in the complete max-flow enumeration.
                    m.model.add_allowed_assignments(list(m.y.values()),[[int(o in p) for o in m.y] for p in admissible])
            else:proven=True
            status='PROVEN' if proven else 'PARTIAL'
    elif st=='INFEASIBLE':status='NO_POLICY_SOLUTION' if force_option else 'INFEASIBLE'
    elif incumbent is not None:status='PARTIAL'
    chosen,assignments=incumbent if incumbent is not None else ([],[])
    err=audit(snapshot,chosen,assignments)
    if err:raise RuntimeError('solver audit failed: '+str(err))
    met=metrics(snapshot,chosen,assignments)
    if floor is not None and incumbent is not None and met['allocations']<floor:raise RuntimeError('participation floor violated')
    return {'engine_version':VERSION,'snapshot_hash':digest,'policy':policy,'status':status,'optimality_proven':proven,
            'maximum_feasible_allocations':maximum,'participation_floor':floor,'forced_option':force_option,'forced_max':forced_max,
            'chosen_options':chosen,'allocations':[list(a) for a in assignments],'metrics':met,'objective_proof':proofs,
            'option_explanations':m.explain(chosen,assignments),'violations':err,
            'model':{'formulation':m.formulation,'equivalence_groups':m.group_count,'variables':len(m.variables),'build_seconds':round(built,6),'coverage_upper_bound_bp':fairness_bound},
            'seconds':round(perf_counter()-start,6),'time_budget_s':time_budget_s}


def compare_alternative(snapshot,original,option_id,time_budget_s=10):
    """Force an unselected option with >=1 seat; keep original proven floor.

    Option counts and conflicts are descriptive. This re-solve provides actual
    counterfactual evidence, only if both sets of objectives are proven.
    """
    if original['snapshot_hash']!=snapshot.digest() or original['status']!='PROVEN' or original['forced_option'] is not None:raise ValueError('requires a proven original recommendation for this snapshot')
    alt=solve(snapshot,original['policy'],time_budget_s,force_option=option_id,reference_max=original['maximum_feasible_allocations'])
    keys={'balanced':['min_coverage_bp','allocations','travel_minutes','unique_students'],'local_first':['local_count','travel_minutes','unique_students'],
          'min_travel':['travel_minutes','unique_students'],'max_participation':['unique_students']}[original['policy']]
    difference=None
    if alt['status']=='NO_POLICY_SOLUTION':reason='forced_option_cannot_meet_original_participation_floor_or_hard_constraints'
    elif alt['status']!='PROVEN':reason='comparison_unproven'
    else:
        for k in keys:
            a,b=original['metrics'][k],alt['metrics'][k]
            if a!=b:
                if (a>b if k=='travel_minutes' else a<b):raise RuntimeError('counterfactual improved proven reference objective')
                difference={'objective':k,'original':a,'forced':b};break
        reason='lower_lexicographic_objective' if difference else 'equal_objectives_alternate_optimum'
    return {'reason':reason,'decisive_difference':difference,'alternative':alt}
