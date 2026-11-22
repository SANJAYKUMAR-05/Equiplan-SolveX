import {describe,it,expect} from 'vitest';
import {dateAt,dateOffset,effective,calendarEvents,minute,hm,splitList} from './model';
describe('availability semantics',()=>{
 it('keeps unknown distinct from explicitly unavailable',()=>{expect(effective([],[],5)).toBeNull();expect(effective([{weekday:5,windows:[]}],[],5)).toEqual([])});
 it('gives date exceptions precedence over weekly repetition',()=>{const weekly=[{weekday:5,windows:[{start:600,end:720}]}];expect(effective(weekly,[{day:5,windows:[]}],5)).toEqual([]);expect(effective(weekly,[],12)).toEqual([{start:600,end:720}])});
 it('creates deterministic 28-day previews and date offsets',()=>{expect(dateAt('2026-11-23',27)).toBe('2026-12-20');expect(dateOffset('2026-11-23','2026-12-20')).toBe(27);expect(calendarEvents('2026-11-23',[{weekday:5,windows:[{start:600,end:720}]}],[])).toHaveLength(4)});
 it('normalizes clock and list fields',()=>{expect(hm(minute('09:30'))).toBe('09:30');expect(splitList('a, b, ,c')).toEqual(['a','b','c'])});
});
