"""Bounded, synthetic-only V1 planning input contract and feasibility rules."""
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from itertools import combinations
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DAY = 1440
HORIZON = 28
Identifier = Annotated[str, Field(strict=True, min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_.:-]+$')]
Minute = Annotated[int, Field(strict=True, ge=0, le=DAY)]
DayIndex = Annotated[int, Field(strict=True, ge=0, le=36524)]  # absolute offset from immutable Monday
Weekday = Annotated[int, Field(strict=True, ge=0, le=6)]
TravelMinute = Annotated[int, Field(strict=True, ge=0, le=720)]
AbsoluteMinute = Annotated[int, Field(strict=True, ge=0, le=DAY*36525)]
Year = Annotated[int, Field(strict=True, ge=1, le=10)]
Policy = Literal['max_participation','local_first','balanced','min_travel']
POLICIES = ('max_participation','local_first','balanced','min_travel')


class Frozen(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


class Window(Frozen):
    start: Minute
    end: Minute

    @model_validator(mode='after')
    def valid_interval(self):
        if self.start >= self.end: raise ValueError('start must precede end')
        return self


class Commitment(Frozen):
    start: AbsoluteMinute
    end: AbsoluteMinute

    @model_validator(mode='after')
    def valid_interval(self):
        if self.start >= self.end: raise ValueError('start must precede end')
        return self


class Weekly(Frozen):
    weekday: Weekday
    windows: Annotated[tuple[Window,...], Field(max_length=12)] = ()


class ExceptionDay(Frozen):
    day: DayIndex
    windows: Annotated[tuple[Window,...], Field(max_length=12)] = ()


class Student(Frozen):
    id: Identifier
    institution: Identifier
    city: Identifier
    year: Year
    weekly: Annotated[tuple[Weekly,...], Field(max_length=7)] = ()
    exceptions: Annotated[tuple[ExceptionDay,...], Field(max_length=256)] = ()
    travel_limit_minutes: TravelMinute = 90  # maximum each way
    commitments: Annotated[tuple[Commitment,...], Field(max_length=32)] = ()
    active: Annotated[bool, Field(strict=True)] = True
    groups: Annotated[tuple[Identifier,...], Field(max_length=32)] = ()

    @model_validator(mode='after')
    def unique_days(self):
        if len({x.weekday for x in self.weekly}) != len(self.weekly): raise ValueError('duplicate weekly day')
        if len({x.day for x in self.exceptions}) != len(self.exceptions): raise ValueError('duplicate exception day')
        return self


class Option(Frozen):
    id: Identifier
    event: Identifier
    day: DayIndex
    start: Minute
    end: Minute
    city: Identifier | None = None
    mode: Literal['physical','online']
    capacity: Annotated[int, Field(strict=True, ge=0, le=2000)]
    resources: Annotated[tuple[Identifier,...], Field(max_length=16)] = ()
    institutions: Annotated[tuple[Identifier,...], Field(max_length=200)] = ()
    years: Annotated[tuple[Year,...], Field(max_length=10)] = ()
    groups: Annotated[tuple[Identifier,...], Field(max_length=32)] = ()
    enabled: Annotated[bool, Field(strict=True)] = True

    @model_validator(mode='after')
    def valid_option(self):
        if self.start>=self.end: raise ValueError('event duration must be positive and same-day')
        if self.mode=='physical' and self.city is None: raise ValueError('physical city required')
        if self.mode=='online' and self.city is not None: raise ValueError('online option city must be null')
        return self


class Route(Frozen):
    origin: Identifier
    destination: Identifier
    outbound_minutes: TravelMinute
    return_minutes: TravelMinute


class Snapshot(Frozen):
    schema_version: Literal['1.0'] = '1.0'
    data_classification: Literal['synthetic'] = 'synthetic'
    week_start: date  # Monday / Asia/Kolkata, fixed minute representation
    timezone: Literal['Asia/Kolkata'] = 'Asia/Kolkata'
    students: Annotated[tuple[Student,...], Field(max_length=2000)]
    options: Annotated[tuple[Option,...], Field(max_length=24)]
    routes: Annotated[tuple[Route,...], Field(max_length=500)] = ()

    @model_validator(mode='after')
    def validate_snapshot(self):
        if self.week_start.weekday()!=0: raise ValueError('week_start must be Monday')
        for name, ids in [('student',[s.id for s in self.students]),('option',[o.id for o in self.options]),('route',[(r.origin,r.destination) for r in self.routes])]:
            if len(set(ids))!=len(ids): raise ValueError(f'duplicate {name} identifier')
        # All options belonging to the same event target the same cohort. Location,
        # time, resources and capacity may differ between options.
        targets = {}
        for o in self.options:
            t=(set(o.institutions),set(o.years),set(o.groups))
            if o.event in targets and targets[o.event]!=t: raise ValueError('candidate options disagree on event targeting')
            targets[o.event]=t
        return self

    def digest(self):
        # A content-addressed snapshot, not an identity claim or signature.
        data=self.model_dump(mode='json')
        data['students'].sort(key=lambda s:s['id']); data['options'].sort(key=lambda o:o['id'])
        data['routes'].sort(key=lambda r:(r['origin'],r['destination']))
        for s in data['students']:
            s['groups']=sorted(set(s['groups']))
            s['weekly'].sort(key=lambda x:x['weekday']);s['exceptions'].sort(key=lambda x:x['day'])
            for d in s['weekly']+s['exceptions']: d['windows'].sort(key=lambda x:(x['start'],x['end']))
            s['commitments'].sort(key=lambda x:(x['start'],x['end']))
        for o in data['options']:
            for k in ['resources','institutions','years','groups']: o[k]=sorted(set(o[k]))
        return sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def overlap(a,b): return a[0]<b[1] and b[0]<a[1]


def covers(windows,begin,end):
    cursor=begin
    for w in sorted(windows,key=lambda w:w.start):
        if w.start<=cursor<w.end: cursor=w.end
        if cursor>=end: return True
    return False


def eligible(s,o):
    return s.active and (not o.institutions or s.institution in o.institutions) and (not o.years or s.year in o.years) and (not o.groups or bool(set(s.groups)&set(o.groups)))


def session_interval(o): return o.day*DAY+o.start, o.day*DAY+o.end


def resource_conflict(a,b):
    return bool(set(a.resources)&set(b.resources)) and overlap(session_interval(a),session_interval(b))


def route_table(snapshot): return {(r.origin,r.destination):(r.outbound_minutes,r.return_minutes) for r in snapshot.routes}


def availability(s,o):
    # Empty explicit override means unavailable; unknown is different from empty.
    for x in s.exceptions:
        if x.day==o.day: return x.windows
    for w in s.weekly:
        if w.weekday==o.day%7: return w.windows
    return None


def check(s,o,routes):
    if not o.enabled: return 'option_disabled', None
    if o.capacity==0: return 'zero_capacity', None
    if not eligible(s,o): return 'ineligible', None
    w=availability(s,o)
    if w is None: return 'availability_unknown', None
    if not covers(w,o.start,o.end): return 'not_full_duration', None
    route=(0,0) if o.mode=='online' else routes.get((s.city,o.city))
    if route is None: return 'route_unknown', None
    a,b=route
    if max(a,b)>s.travel_limit_minutes: return 'travel_limit', None
    if o.start-a<0 or o.end+b>DAY or not covers(w,o.start-a,o.end+b): return 'travel_window', None
    footprint=(o.day*DAY+o.start-a,o.day*DAY+o.end+b)
    if any(overlap(footprint,(c.start,c.end)) for c in s.commitments): return 'existing_commitment',None
    return 'feasible',(o.id,footprint[0],footprint[1],a+b,int(o.mode=='physical' and s.city==o.city))


def denominators(snapshot):
    return Counter(s.institution for s in snapshot.students if any(o.enabled and o.capacity>0 and eligible(s,o) for o in snapshot.options))


def audit(snapshot,chosen,allocations):
    """Audit a candidate result; no solver objects used."""
    students={s.id:s for s in snapshot.students}; opts={o.id:o for o in snapshot.options}; routes=route_table(snapshot)
    errors=[]; by_student=defaultdict(list); by_option=Counter()
    if len(set(chosen))!=len(chosen): errors.append('duplicate_option')
    if any(oid not in opts for oid in chosen): return ['unknown_option']
    if len({opts[oid].event for oid in chosen})!=len(chosen): errors.append('multiple_options_per_event')
    if any(resource_conflict(opts[a],opts[b]) for a,b in combinations(chosen,2)): errors.append('resource_conflict')
    if len(set(allocations))!=len(allocations): errors.append('duplicate_allocation')
    for sid,oid in allocations:
        if sid not in students or oid not in opts or oid not in chosen:
            errors.append('unknown_or_unselected_allocation'); continue
        reason,fp=check(students[sid],opts[oid],routes)
        if reason!='feasible': errors.append(reason);continue
        by_student[sid].append((fp[1],fp[2]));by_option[oid]+=1
    for oid in chosen:
        if by_option[oid]==0: errors.append('empty_selected_option')
        if by_option[oid]>opts[oid].capacity: errors.append('capacity_violation')
    for intervals in by_student.values():
        if any(overlap(a,b) for a,b in combinations(intervals,2)): errors.append('student_conflict')
    return sorted(set(errors))


def metrics(snapshot,chosen,allocations):
    sm={s.id:s for s in snapshot.students};om={o.id:o for o in snapshot.options};routes=route_table(snapshot)
    reached={sid for sid,_ in allocations};n=denominators(snapshot);served=Counter(sm[sid].institution for sid in reached)
    coverage={i:{'eligible':total,'reached':served[i],'basis_points':10000*served[i]//total} for i,total in sorted(n.items())}
    costs=[check(sm[sid],om[oid],routes)[1] for sid,oid in allocations]
    return {'allocations':len(allocations),'unique_students':len(reached),'institutions_reached':sum(v['reached']>0 for v in coverage.values()),
            'targeted_institutions':len(coverage),'min_coverage_bp':min((v['basis_points'] for v in coverage.values()),default=0),
            'travel_minutes':sum(c[3] for c in costs),'local_count':sum(c[4] for c in costs),'coverage':coverage}
