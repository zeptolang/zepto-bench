```zepto
# Weather stations service.
# Keys: the operator's key is in ADMIN_KEY; each station has its own key.
# Measurements are keyed by "station:time" so a repeated time replaces the old value.

table Station { name: str unique, unit: str, key: str unique, last_time: int?, last_value: float?, high: float?, low: float? }
table Measurement { key: str unique, station_id: int, time: int, value: float }

struct Caller { admin: bool, station: int }
struct NewStation { name: str(1..60), unit: str(1..10) }
struct Sample { time: int(0..4102444800), value: float }
struct Batch { measurements: [Sample](1..1000) }
struct Limits { high: float, low: float }
struct StationOut { id: int, name: str, unit: str, last_time: int?, last_value: float? }
struct NewStationOut { id: int, name: str, unit: str, key: str }
struct Point { time: int, value: float }
struct Bucket { start: int, count: int, min: float, max: float, mean: float, median: float }
struct Alarm { start: int, end: int?, peak: float }

# Any valid key (operator or station). 401 if missing or unknown.
fn check_key(req: Request) -> Caller {
    let k = req.header("X-Key")
    if k == none { fail(401, "missing X-Key header") }
    let key = k!
    let admin = env("ADMIN_KEY")
    if admin != none and admin! == key { return Caller(true, 0) }
    let s = Station.find(key=key)
    if s == none { fail(401, "unknown key") }
    return Caller(false, s.id)
}

# Only the operator. 401 for missing or unknown key, 403 for a station key.
fn admin_key(req: Request) -> Caller {
    let c = check_key(req)
    if not c.admin { fail(403, "only the operator may do this") }
    return c
}

# Station endpoints: a station key only for its own station, operator for any.
fn station_for(c: Caller, id: int) -> Station {
    if not c.admin and c.station != id { fail(403, "this key belongs to another station") }
    return Station.get(id) ?? fail(404, "no such station")
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/stations" (c: Caller = admin_key, body: NewStation) -> 201 NewStationOut {
    if Station.find(name=body.name) != none { fail(409, "this name is taken") }
    let st = Station.add(name=body.name, unit=body.unit, key=random_token(40))
    return NewStationOut(st.id, st.name, st.unit, st.key)
}

route GET "/stations" (c: Caller = admin_key, sort: str("name" | "-name") = "name", q: str = "") -> [StationOut] {
    let found = [s for s in Station if q.lower() in s.name.lower()]
    let desc = sort == "-name"
    found.sort(key=s => s.name, reverse=desc)
    return [StationOut(s.id, s.name, s.unit, s.last_time, s.last_value) for s in found]
}

route POST "/stations/{id}/key" (c: Caller = admin_key, id: int) -> {str: str} {
    let st = Station.get(id) ?? fail(404, "no such station")
    st.key = random_token(40)
    return {"key": st.key}
}

route DELETE "/stations/{id}" (c: Caller = admin_key, id: int) {
    let st = Station.get(id) ?? fail(404, "no such station")
    for m in Measurement.all(station_id=id) { m.delete() }
    st.delete()
}

route POST "/stations/{id}/measurements" (c: Caller = check_key, id: int, body: Batch) -> {str: int} {
    let st = station_for(c, id)
    for s in body.measurements {
        if s.value < -1000000.0 or s.value > 1000000.0 { fail(400, "value must be between -1000000 and 1000000") }
    }
    for s in body.measurements {
        let key = f"{id}:{s.time}"
        let old = Measurement.find(key=key)
        if old == none {
            Measurement.add(key=key, station_id=id, time=s.time, value=s.value)
        } else {
            let m = old!
            m.value = s.value
        }
        if st.last_time == none or s.time >= st.last_time! {
            st.last_time = s.time
            st.last_value = s.value
        }
    }
    return {"received": len(body.measurements)}
}

route GET "/stations/{id}/measurements" (c: Caller = check_key, id: int, from: int(0..4102444800) = 0, to: int(0..4102444800) = 4102444800, limit: int(1..1000) = 100) -> [Point] {
    station_for(c, id)
    let rows = [m for m in Measurement.all(station_id=id) if m.time >= from and m.time < to]
    rows.sort(key=m => m.time)
    return [Point(m.time, m.value) for m in rows[:limit]]
}

route GET "/stations/{id}/summary" (c: Caller = check_key, id: int, from: int(0..4102444800), to: int(0..4102444800), step: int(60..86400)) -> [Bucket] {
    station_for(c, id)
    if from >= to { fail(400, "from must be before to") }
    let pieces = (to - from + step - 1) // step
    if pieces > 1000 { fail(400, "too many pieces, use a larger step or a shorter range") }
    let groups: {int: [float]} = {}
    for m in Measurement.all(station_id=id) {
        if m.time >= from and m.time < to {
            groups.setdefault((m.time - from) // step, []).append(m.value)
        }
    }
    let out: [Bucket] = []
    for b in range(pieces) {
        if b in groups {
            let vals = groups[b]
            vals.sort()
            let n = len(vals)
            let mid = n // 2
            let median = if n % 2 == 1 { vals[mid] } else { (vals[mid - 1] + vals[mid]) / 2 }
            let mean = sum(vals) / n
            out.append(Bucket(from + b * step, n, vals[0], vals[n - 1], round(mean, 3), round(median, 3)))
        }
    }
    return out
}

route PUT "/stations/{id}/limits" (c: Caller = admin_key, id: int, body: Limits) -> Limits {
    let st = Station.get(id) ?? fail(404, "no such station")
    if body.high < -1000000.0 or body.high > 1000000.0 or body.low < -1000000.0 or body.low > 1000000.0 {
        fail(400, "limits must be between -1000000 and 1000000")
    }
    if body.low > body.high { fail(400, "low must not be greater than high") }
    st.high = body.high
    st.low = body.low
    return Limits(body.high, body.low)
}

route GET "/stations/{id}/alarms" (c: Caller = check_key, id: int) -> [Alarm] {
    let st = station_for(c, id)
    let out: [Alarm] = []
    if st.high == none or st.low == none { return out }
    let hi = st.high!
    let lo = st.low!
    let ms = Measurement.all(station_id=id)
    ms.sort(key=m => m.time)
    let active = false
    let start = 0
    let peak = 0.0
    for m in ms {
        if active {
            if m.value > peak { peak = m.value }
            if m.value < lo {
                out.append(Alarm(start, m.time, peak))
                active = false
            }
        } elif m.value > hi {
            active = true
            start = m.time
            peak = m.value
        }
    }
    if active { out.append(Alarm(start, none, peak)) }
    return out
}

fn main() {
    serve(port=int(args()[0]), data=args()[1])
}
```