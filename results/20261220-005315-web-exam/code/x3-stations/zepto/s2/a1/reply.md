```zepto
# Weather stations service: stations, measurements, summaries and alarms.

table Station {
    name: str unique,
    unit: str,
    token: str unique,
    high: float?,
    low: float?,
    last_time: int?,
    last_value: float?
}

table Reading {
    station_id: int,
    time: int,
    value: float
}

struct Caller { admin: bool, station: int }

struct StationIn { name: str(1..60), unit: str(1..10) }
struct StationOut { id: int, name: str, unit: str, last_time: int?, last_value: float? }
struct StationCreated { id: int, name: str, unit: str, key: str }
struct Point { time: int(0..4102444800), value: float(-1000000.0..1000000.0) }
struct PointsIn { measurements: [Point](1..1000) }
struct ReadingOut { time: int, value: float }
struct SummaryOut { start: int, count: int, min: float, max: float, mean: float, median: float }
struct LimitsIn { high: float(-1000000.0..1000000.0), low: float(-1000000.0..1000000.0) }
struct LimitsOut { high: float, low: float }
struct AlarmOut { start: int, end: int?, peak: float }

fn admin_key() -> str {
    return env("ADMIN_KEY") ?? ""
}

# Reads the X-Key header and says who is calling.
fn authenticate(req: Request) -> Caller {
    let k = req.header("X-Key") ?? ""
    if k == "" { fail(401, "missing X-Key header") }
    if k == admin_key() { return Caller(admin=true, station=0) }
    let st = Station.find(token=k)
    if st == none { fail(401, "unknown key") }
    return Caller(admin=false, station=st.id)
}

# Only the operator may use these endpoints.
fn authenticate_admin(req: Request) -> Caller {
    let c = authenticate(req)
    if not c.admin { fail(403, "operator key required") }
    return c
}

# Checks that the caller may use station id, and returns that station.
fn station_for(c: Caller, id: int) -> Station {
    if not c.admin and c.station != id { fail(403, "this key belongs to another station") }
    return Station.get(id) ?? fail(404, "no such station")
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/stations" (c: Caller = authenticate_admin, body: StationIn) -> 201 StationCreated {
    if Station.find(name=body.name) != none { fail(409, "this name is taken") }
    let key = random_token(32)
    let s = Station.add(name=body.name, unit=body.unit, token=key, high=none, low=none, last_time=none, last_value=none)
    return StationCreated(id=s.id, name=s.name, unit=s.unit, key=key)
}

route GET "/stations" (c: Caller = authenticate_admin, sort: str("name" | "-name") = "name", q: str = "") -> [StationOut] {
    let found = [s for s in Station if q.lower() in s.name.lower()]
    let descending = sort == "-name"
    found.sort(key=s => s.name, reverse=descending)
    return [StationOut(id=s.id, name=s.name, unit=s.unit, last_time=s.last_time, last_value=s.last_value) for s in found]
}

route POST "/stations/{id}/key" (c: Caller = authenticate_admin, id: int) -> {str: str} {
    let st = Station.get(id) ?? fail(404, "no such station")
    let key = random_token(32)
    st.token = key
    return {"key": key}
}

route DELETE "/stations/{id}" (c: Caller = authenticate_admin, id: int) {
    let st = Station.get(id) ?? fail(404, "no such station")
    for r in Reading.all(station_id=id) {
        r.delete()
    }
    st.delete()
}

route POST "/stations/{id}/measurements" (c: Caller = authenticate, id: int, body: PointsIn) -> {str: int} {
    let st = station_for(c, id)
    for p in body.measurements {
        let old = Reading.find(station_id=id, time=p.time)
        if old != none {
            old.value = p.value
        } else {
            Reading.add(station_id=id, time=p.time, value=p.value)
        }
        if p.time >= (st.last_time ?? -1) {
            st.last_time = p.time
            st.last_value = p.value
        }
    }
    return {"received": len(body.measurements)}
}

route GET "/stations/{id}/measurements" (c: Caller = authenticate, id: int, from: int(0..4102444800) = 0, to: int(0..4102444800) = 4102444800, limit: int(1..1000) = 100) -> [ReadingOut] {
    station_for(c, id)
    let rows = [r for r in Reading.all(station_id=id) if r.time >= from and r.time < to]
    rows.sort(key=r => r.time)
    return [ReadingOut(time=r.time, value=r.value) for r in rows[:limit]]
}

route GET "/stations/{id}/summary" (c: Caller = authenticate, id: int, from: int(0..4102444800), to: int(0..4102444800), step: int(60..86400)) -> [SummaryOut] {
    station_for(c, id)
    if from >= to { fail(400, "from must be before to") }
    let n = (to - from + step - 1) // step
    if n > 1000 { fail(400, "too many pieces, use a bigger step") }
    let buckets: [[float]] = [[] for _ in range(n)]
    for r in Reading.all(station_id=id) {
        if r.time >= from and r.time < to {
            buckets[(r.time - from) // step].append(r.value)
        }
    }
    let out: [SummaryOut] = []
    for i in range(n) {
        let vals = buckets[i]
        let k = len(vals)
        if k == 0 { continue }
        vals.sort()
        let mid = if k % 2 == 1 { vals[k // 2] } else { (vals[k // 2 - 1] + vals[k // 2]) / 2 }
        let mean = sum(vals) / k
        out.append(SummaryOut(start=from + i * step, count=k, min=vals[0], max=vals[k - 1], mean=round(mean, 3), median=round(mid, 3)))
    }
    return out
}

route PUT "/stations/{id}/limits" (c: Caller = authenticate_admin, id: int, body: LimitsIn) -> LimitsOut {
    let st = Station.get(id) ?? fail(404, "no such station")
    if body.low > body.high { fail(400, "low must not be greater than high") }
    st.high = body.high
    st.low = body.low
    return LimitsOut(high=body.high, low=body.low)
}

route GET "/stations/{id}/alarms" (c: Caller = authenticate, id: int) -> [AlarmOut] {
    let st = station_for(c, id)
    if st.high == none or st.low == none { return [] }
    let hi = st.high!
    let lo = st.low!
    let ms = Reading.all(station_id=id)
    ms.sort(key=r => r.time)
    let out: [AlarmOut] = []
    let active = false
    let start = 0
    let peak = 0.0
    for r in ms {
        if active {
            if r.value > peak { peak = r.value }
            if r.value < lo {
                out.append(AlarmOut(start=start, end=r.time, peak=peak))
                active = false
            }
        } elif r.value > hi {
            active = true
            start = r.time
            peak = r.value
        }
    }
    if active {
        out.append(AlarmOut(start=start, end=none, peak=peak))
    }
    return out
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```