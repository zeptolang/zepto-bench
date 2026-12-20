```zepto
# Job queue service: keys, producers, workers, leases.

table Key {
    name: str
    role: str
    queues: [str]
    hash: str unique
}

table Job {
    queue: str
    payload: Json
    priority: int
    max_attempts: int
    ukey: str?
    state: str
    attempts: int
    result: Json?
    error: str?
    lease: str?
    lease_until: int
    available_at: int
}

struct Caller { id: int, role: str, queues: [str] }

struct JobIn { queue: str, payload: Json, priority: int(0..9) = 5, delay: int(0..3600) = 0, max_attempts: int(1..10) = 3, unique: str? = none }
struct ClaimIn { queue: str, seconds: int(1..3600) = 60 }
struct LeaseIn { lease: str, seconds: int(1..3600) = 60 }
struct DoneIn { lease: str, result: Json? = none }
struct FailIn { lease: str, error: str(1..500), retry_in: int(0..3600) = 0 }
struct KeyIn { name: str(1..50), role: str("producer" | "worker"), queues: [str(1..40, "[a-z0-9-]+")](1..20) }
struct KeyOut { id: int, name: str, role: str, queues: [str], key: str }
struct KeyPub { id: int, name: str, role: str, queues: [str] }

struct JobOut { id: int, queue: str, payload: Json, priority: int, max_attempts: int, unique: str?, state: str, attempts: int, result: Json?, error: str? }
struct ClaimOut { id: int, queue: str, payload: Json, priority: int, max_attempts: int, unique: str?, state: str, attempts: int, result: Json?, error: str?, lease: str }
struct StatOut { queue: str, waiting: int, running: int, done: int, failed: int, cancelled: int }

fn identify(req: Request) -> Caller {
    let token = req.bearer()
    if token == "" { fail(401, "send the key in the Authorization header") }
    if token == (env("ADMIN_KEY") ?? "") { return Caller(0, "admin", []) }
    let k = Key.find(hash=sha256(token)) ?? fail(401, "unknown key")
    return Caller(k.id, k.role, k.queues)
}

fn admin_only(req: Request) -> Caller {
    let c = identify(req)
    if c.role != "admin" { fail(403, "admin only") }
    return c
}

fn producer_only(req: Request) -> Caller {
    let c = identify(req)
    if c.role != "producer" { fail(403, "producers only") }
    return c
}

fn worker_only(req: Request) -> Caller {
    let c = identify(req)
    if c.role != "worker" { fail(403, "workers only") }
    return c
}

fn any_role(req: Request) -> Caller {
    let c = identify(req)
    if c.role == "admin" { fail(403, "not for the admin key") }
    return c
}

fn allowed(me: Caller, queue: str) {
    if queue not in me.queues { fail(403, f"this key may not use the queue {queue}") }
}

fn visible(me: Caller, id: int) -> Job {
    let j = Job.get(id) ?? fail(404, "no such job")
    if j.queue not in me.queues { fail(404, "no such job") }
    return j
}

# Ends the current attempt of a job: retry later, or failed for good.
fn finish_attempt(j: Job, error: str, retry_in: int) {
    j.lease = none
    j.lease_until = 0
    j.error = error
    if j.attempts >= j.max_attempts {
        j.state = "failed"
    } else {
        j.state = "waiting"
        j.available_at = now_ms() + retry_in * 1000
    }
}

# Expired leases become timeouts. Runs before every job request.
fn sweep() {
    let now = now_ms()
    for j in Job.all(state="running") {
        if j.lease_until <= now {
            finish_attempt(j, "timeout", 0)
        }
    }
}

fn owned(me: Caller, id: int, lease: str) -> Job {
    sweep()
    let j = visible(me, id)
    if j.state != "running" or (j.lease ?? "") != lease {
        fail(409, "this lease is not the current attempt of the job")
    }
    return j
}

fn count_jobs(queue: str, state: str) -> int {
    return len(Job.all(queue=queue, state=state))
}

fn job_out(j: Job) -> JobOut {
    return JobOut(j.id, j.queue, j.payload, j.priority, j.max_attempts, j.ukey, j.state, j.attempts, j.result, j.error)
}

fn claim_out(j: Job, lease: str) -> ClaimOut {
    return ClaimOut(j.id, j.queue, j.payload, j.priority, j.max_attempts, j.ukey, j.state, j.attempts, j.result, j.error, lease)
}

fn json_reply(text: str, status: int) -> Response {
    return Response(text, status=status, type="application/json")
}

route GET "/health" () -> str {
    return "ok"
}

route POST "/keys" (admin: Caller = admin_only, body: KeyIn) -> 201 KeyOut {
    let raw = random_token(length=40)
    let k = Key.add(name=body.name, role=body.role, queues=body.queues, hash=sha256(raw))
    return KeyOut(k.id, k.name, k.role, k.queues, raw)
}

route GET "/keys" (admin: Caller = admin_only) -> [KeyPub] {
    return [KeyPub(k.id, k.name, k.role, k.queues) for k in Key]
}

route DELETE "/keys/{id}" (admin: Caller = admin_only, id: int) {
    let k = Key.get(id) ?? fail(404, "no such key")
    k.delete()
}

route POST "/jobs" (me: Caller = producer_only, body: JobIn) -> Response {
    allowed(me, body.queue)
    let is_object = match body.payload {
        JMap(_) => true
        _ => false
    }
    if not is_object { fail(400, "payload must be a JSON object") }
    if body.unique != none and (len(body.unique!) < 1 or len(body.unique!) > 100) {
        fail(400, "unique must have 1-100 characters")
    }
    sweep()
    let u = body.unique
    if u != none {
        for old in Job.all(queue=body.queue, ukey=u!) {
            if old.state == "waiting" or old.state == "running" {
                return json_reply(to_json(job_out(old)), 200)
            }
        }
    }
    let j = Job.add(queue=body.queue, payload=body.payload, priority=body.priority, max_attempts=body.max_attempts, ukey=u, state="waiting", attempts=0, lease_until=0, available_at=now_ms() + body.delay * 1000)
    return json_reply(to_json(job_out(j)), 201)
}

route GET "/jobs" (me: Caller = any_role, queue: str = "", state: str("" | "waiting" | "running" | "done" | "failed" | "cancelled") = "", sort: str("id" | "-id" | "-priority") = "id", limit: int(1..100) = 50) -> [JobOut] {
    sweep()
    let qs: [str] = []
    if queue != "" {
        allowed(me, queue)
        qs.append(queue)
    } else {
        qs.extend(sorted(set(me.queues)))
    }
    let rows: [Job] = []
    for q in qs {
        if state == "" {
            rows.extend(Job.all(queue=q))
        } else {
            rows.extend(Job.all(queue=q, state=state))
        }
    }
    if sort == "id" {
        rows.sort(key=j => j.id)
    } elif sort == "-id" {
        rows.sort(key=j => -j.id)
    } else {
        rows.sort(key=j => (-j.priority, j.id))
    }
    return [job_out(j) for j in rows[:limit]]
}

route GET "/jobs/{id}" (me: Caller = any_role, id: int) -> JobOut {
    sweep()
    let j = visible(me, id)
    return job_out(j)
}

route POST "/jobs/{id}/cancel" (me: Caller = producer_only, id: int) -> JobOut {
    sweep()
    let j = visible(me, id)
    if j.state != "waiting" { fail(409, "only waiting jobs can be cancelled") }
    j.state = "cancelled"
    return job_out(j)
}

route GET "/stats" (me: Caller = any_role) -> [StatOut] {
    sweep()
    let rows: [StatOut] = []
    for q in sorted(set(me.queues)) {
        rows.append(StatOut(q, count_jobs(q, "waiting"), count_jobs(q, "running"), count_jobs(q, "done"), count_jobs(q, "failed"), count_jobs(q, "cancelled")))
    }
    return rows
}

route POST "/claim" (me: Caller = worker_only, body: ClaimIn) -> Response {
    allowed(me, body.queue)
    sweep()
    let now = now_ms()
    let best: Job? = none
    for w in Job.all(queue=body.queue, state="waiting") {
        if w.available_at <= now {
            if best == none or w.priority > best!.priority {
                best = w
            }
        }
    }
    if best == none { return Response("", status=204, type="text/plain") }
    let j = best!
    let lease = random_token(length=32)
    j.state = "running"
    j.attempts += 1
    j.lease = lease
    j.lease_until = now + body.seconds * 1000
    return json_reply(to_json(claim_out(j, lease)), 200)
}

route POST "/jobs/{id}/extend" (me: Caller = worker_only, id: int, body: LeaseIn) -> JobOut {
    let j = owned(me, id, body.lease)
    j.lease_until = now_ms() + body.seconds * 1000
    return job_out(j)
}

route POST "/jobs/{id}/done" (me: Caller = worker_only, id: int, body: DoneIn) -> JobOut {
    let j = owned(me, id, body.lease)
    j.state = "done"
    j.result = body.result
    j.lease = none
    j.lease_until = 0
    return job_out(j)
}

route POST "/jobs/{id}/fail" (me: Caller = worker_only, id: int, body: FailIn) -> JobOut {
    let j = owned(me, id, body.lease)
    finish_attempt(j, body.error, body.retry_in)
    return job_out(j)
}

fn main() {
    serve(port=int(args()[0]), data=args()[1], max_body=100000)
}
```