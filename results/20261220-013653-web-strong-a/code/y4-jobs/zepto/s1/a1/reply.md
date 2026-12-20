```zepto
# Job queue service: API keys, jobs, workers with leases, and stats.

struct NewKey {
    name: str(1..50)
    role: str("producer" | "worker")
    queues: [str(1..40, "[a-z0-9-]+")](1..20)
}

struct KeyOut {
    id: int
    name: str
    role: str
    queues: [str]
}

struct KeyCreated {
    id: int
    name: str
    role: str
    queues: [str]
    key: str
}

struct Caller {
    id: int
    role: str
    queues: [str]
}

struct NewJob {
    queue: str
    payload: Json
    priority: int(0..9) = 5
    delay: int(0..3600) = 0
    max_attempts: int(1..10) = 3
    unique: str?
}

struct JobOut {
    id: int
    queue: str
    payload: Json
    priority: int
    max_attempts: int
    unique: str?
    state: str
    attempts: int
    result: Json?
    error: str?
}

struct ClaimOut {
    id: int
    queue: str
    payload: Json
    priority: int
    max_attempts: int
    unique: str?
    state: str
    attempts: int
    result: Json?
    error: str?
    lease: str
}

struct ClaimIn {
    queue: str
    seconds: int(1..3600) = 60
}

struct ExtendIn {
    lease: str
    seconds: int(1..3600) = 60
}

struct DoneIn {
    lease: str
    result: Json?
}

struct FailIn {
    lease: str
    error: str(1..500)
    retry_in: int(0..3600) = 0
}

struct QueueStat {
    queue: str
    waiting: int
    running: int
    done: int
    failed: int
    cancelled: int
}

table Key {
    name: str
    role: str
    queues: [str]
    keyhash: str unique
}

table Job {
    queue: str
    payload: Json
    priority: int
    max_attempts: int
    uniq: str?
    state: str
    attempts: int
    result: Json?
    error: str?
    available_at: int
    lease: str = ""
    lease_until: int = 0
}

# ---------- helpers ----------

fn js(status: int, text: str) -> Response {
    return Response(text, status=status, type="application/json")
}

fn job_out(j: Job) -> JobOut {
    return JobOut(j.id, j.queue, j.payload, j.priority, j.max_attempts, j.uniq, j.state, j.attempts, j.result, j.error)
}

fn claim_out(j: Job) -> ClaimOut {
    return ClaimOut(j.id, j.queue, j.payload, j.priority, j.max_attempts, j.uniq, j.state, j.attempts, j.result, j.error, j.lease)
}

# Ends the current attempt: final failure or back to waiting.
fn end_attempt(j: Job, err: str, delay_ms: int) {
    j.lease = ""
    j.lease_until = 0
    j.error = err
    if j.attempts >= j.max_attempts {
        j.state = "failed"
    } else {
        j.state = "waiting"
        j.available_at = now_ms() + delay_ms
    }
}

# Attempts whose lease ran out fail with the error "timeout".
fn expire() {
    let now = now_ms()
    for c in Job.all(state="running") {
        if c.lease_until <= now {
            end_attempt(c, "timeout", 0)
        }
    }
}

fn who(req: Request) -> Caller {
    expire()
    let token = req.bearer()
    if token == "" { fail(401, "missing key: send Authorization: Bearer <key>") }
    let admin = env("ADMIN_KEY")
    if admin != none and token == admin! {
        return Caller(0, "admin", [])
    }
    let k = Key.find(keyhash=sha256(token))
    if k == none { fail(401, "unknown key") }
    return Caller(k.id, k.role, k.queues)
}

fn auth_admin(req: Request) -> Caller {
    let c = who(req)
    if c.role != "admin" { fail(403, "only the administrator may do this") }
    return c
}

fn auth_producer(req: Request) -> Caller {
    let c = who(req)
    if c.role != "producer" { fail(403, "only producers may do this") }
    return c
}

fn auth_worker(req: Request) -> Caller {
    let c = who(req)
    if c.role != "worker" { fail(403, "only workers may do this") }
    return c
}

fn auth_client(req: Request) -> Caller {
    let c = who(req)
    if c.role == "admin" { fail(403, "the administrator may not use jobs") }
    return c
}

fn check_queue(me: Caller, queue: str) {
    if queue not in me.queues { fail(403, f"this key may not use the queue {queue}") }
}

fn visible_job(me: Caller, id: int) -> Job {
    let j = Job.get(id) ?? fail(404, "no such job")
    if j.queue not in me.queues { fail(404, "no such job") }
    return j
}

fn check_lease(j: Job, lease: str) {
    if j.state != "running" or j.lease != lease {
        fail(409, "this lease does not belong to the current attempt")
    }
}

# ---------- routes ----------

route GET "/health" () -> str {
    return "ok"
}

route POST "/keys" (me: Caller = auth_admin, body: NewKey) -> 201 KeyCreated {
    let key = random_token(40)
    let k = Key.add(name=body.name, role=body.role, queues=body.queues, keyhash=sha256(key))
    return KeyCreated(k.id, k.name, k.role, k.queues, key)
}

route GET "/keys" (me: Caller = auth_admin) -> [KeyOut] {
    return [KeyOut(k.id, k.name, k.role, k.queues) for k in Key]
}

route DELETE "/keys/{id}" (me: Caller = auth_admin, id: int) {
    let k = Key.get(id) ?? fail(404, "no such key")
    k.delete()
}

route POST "/jobs" (me: Caller = auth_producer, body: NewJob) -> Response {
    check_queue(me, body.queue)
    let is_object = match body.payload {
        JMap(_) => true
        _ => false
    }
    if not is_object { fail(400, "payload must be a JSON object") }
    if body.unique != none {
        let text = body.unique!
        let n = len(list(text))
        if n < 1 or n > 100 { fail(400, "unique must have 1 to 100 characters") }
        # A waiting or running job with the same unique text is returned instead.
        for other in Job.all(uniq=text) {
            if other.queue == body.queue and (other.state == "waiting" or other.state == "running") {
                return js(200, to_json(job_out(other)))
            }
        }
    }
    let j = Job.add(queue=body.queue, payload=body.payload, priority=body.priority, max_attempts=body.max_attempts, uniq=body.unique, state="waiting", attempts=0, available_at=now_ms() + body.delay * 1000)
    return js(201, to_json(job_out(j)))
}

route GET "/jobs/{id}" (me: Caller = auth_client, id: int) -> JobOut {
    let j = visible_job(me, id)
    return job_out(j)
}

route GET "/jobs" (me: Caller = auth_client, queue: str = "", state: str("" | "waiting" | "running" | "done" | "failed" | "cancelled") = "", sort: str("id" | "-id" | "-priority") = "id", limit: int(1..100) = 50) -> [JobOut] {
    if queue != "" { check_queue(me, queue) }
    let qs: {str} = set(me.queues)
    if queue != "" { qs = {queue} }
    let found: [Job] = []
    for q in qs {
        for c in Job.all(queue=q) {
            if state == "" or c.state == state {
                found.append(c)
            }
        }
    }
    if sort == "-priority" {
        found.sort(key=c => (-c.priority, c.id))
    } elif sort == "-id" {
        found.sort(key=c => -c.id)
    } else {
        found.sort(key=c => c.id)
    }
    return [job_out(c) for c in found[:limit]]
}

route POST "/jobs/{id}/cancel" (me: Caller = auth_producer, id: int) -> JobOut {
    let j = visible_job(me, id)
    if j.state != "waiting" { fail(409, "only waiting jobs can be cancelled") }
    j.state = "cancelled"
    return job_out(j)
}

route GET "/stats" (me: Caller = auth_client) -> [QueueStat] {
    let out: [QueueStat] = []
    for q in sorted(set(me.queues)) {
        let counts = {"waiting": 0, "running": 0, "done": 0, "failed": 0, "cancelled": 0}
        for c in Job.all(queue=q) {
            counts[c.state] += 1
        }
        out.append(QueueStat(q, counts["waiting"], counts["running"], counts["done"], counts["failed"], counts["cancelled"]))
    }
    return out
}

route POST "/claim" (me: Caller = auth_worker, body: ClaimIn) -> Response {
    check_queue(me, body.queue)
    let now = now_ms()
    let best: Job? = none
    for c in Job.all(queue=body.queue, state="waiting") {
        if c.available_at > now { continue }
        if best == none {
            best = c
        } elif c.priority > best!.priority or (c.priority == best!.priority and c.id < best!.id) {
            best = c
        }
    }
    if best == none { return Response("", status=204, type="application/json") }
    let j = best!
    j.state = "running"
    j.attempts += 1
    j.lease = random_token(32)
    j.lease_until = now + body.seconds * 1000
    return js(200, to_json(claim_out(j)))
}

route POST "/jobs/{id}/extend" (me: Caller = auth_worker, id: int, body: ExtendIn) -> JobOut {
    let j = visible_job(me, id)
    check_lease(j, body.lease)
    j.lease_until = now_ms() + body.seconds * 1000
    return job_out(j)
}

route POST "/jobs/{id}/done" (me: Caller = auth_worker, id: int, body: DoneIn) -> JobOut {
    let j = visible_job(me, id)
    check_lease(j, body.lease)
    j.state = "done"
    j.result = body.result
    j.lease = ""
    j.lease_until = 0
    return job_out(j)
}

route POST "/jobs/{id}/fail" (me: Caller = auth_worker, id: int, body: FailIn) -> JobOut {
    let j = visible_job(me, id)
    check_lease(j, body.lease)
    end_attempt(j, body.error, body.retry_in * 1000)
    return job_out(j)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=100000)
}
```