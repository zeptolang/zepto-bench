import heapq
import sys


class Proc:
    def __init__(self, num, name, arrival, prio):
        self.num, self.name, self.arrival, self.prio = num, name, arrival, prio
        self.code = []
        self.pc = 0
        self.state = None       # None, ready, running, blocked, ended
        self.since = 0          # time of the last change of state
        self.spent = {"ready": 0, "running": 0, "blocked": 0}
        self.ticket = 0
        self.left = 0           # rest of the current run
        self.core = None
        self.last = None
        self.slice_end = 0
        self.locks = []
        self.want = None        # lock it is blocked at
        self.blocked_no = 0
        self.end = None
        self.got = 0
        self.joiners = []


class Sim:
    def __init__(self, data):
        lines = [x.split() for x in data.split("\n") if x.strip()]
        self.ncores, self.q = int(lines[0][1]), int(lines[0][3])
        self.procs = []
        self.byname = {}
        for w in lines[1:]:
            if w[0] == "proc":
                p = Proc(len(self.procs), w[1], int(w[2]), int(w[3]))
                self.procs.append(p)
                self.byname[w[1]] = p
            else:
                self.procs[-1].code.append((w[0], int(w[1]) if w[0] in ("run", "sleep", "prio") else w[-1]))
        self.cores = [None] * self.ncores
        self.busy = [0] * self.ncores
        self.owner = {}
        self.waiting = {}      # lock -> blocked processes in order
        self.tickets = 0
        self.ready = []        # unordered
        self.out = []
        self.t = 0
        self.alarms = [(p.arrival, p.num) for p in self.procs]
        heapq.heapify(self.alarms)

    def priority(self, p):
        best = p.prio
        if not p.locks:
            return best
        seen = {p.num}
        todo = [p]
        while todo:
            for m in todo.pop().locks:
                for w in self.waiting.get(m, ()):
                    if w.num not in seen:
                        seen.add(w.num)
                        best = max(best, w.prio)
                        todo.append(w)
        return best

    def change(self, p, state):
        if p.state in p.spent:
            p.spent[p.state] += self.t - p.since
            if p.state == "running":
                self.busy[p.core] += self.t - p.since
                self.cores[p.core] = None
                p.core = None
        if state == "ready":
            self.ready.append(p)
        elif p.state == "ready":
            self.ready.remove(p)
        p.state, p.since = state, self.t

    def wake(self, p):
        self.tickets += 1
        p.ticket = self.tickets
        self.change(p, "ready")

    def release(self, p, m):
        p.locks.remove(m)
        del self.owner[m]
        ws = self.waiting.get(m)
        if ws:
            w = max(ws, key=lambda x: self.priority(x))  # the first one of the largest
            ws.remove(w)
            self.owner[m] = w
            w.locks.append(m)
            self.wake(w)

    def finish(self, p, how):
        self.out.append(f"{self.t} {p.name} {how}")
        self.change(p, "ended")
        p.end = self.t
        while p.locks:
            self.release(p, p.locks[0])
        for j in sorted(p.joiners, key=lambda x: x.num):
            self.wake(j)

    def kill(self, p):
        """kills a process in any state, not called for the one that executes"""
        if p.state in (None, "blocked"):
            self.alarms = [a for a in self.alarms if a[1] != p.num]
            heapq.heapify(self.alarms)
            for ws in (*self.waiting.values(), *(o.joiners for o in self.procs)):
                if p in ws:
                    ws.remove(p)
        self.finish(p, "killed")

    def execute(self, p):
        while True:
            if p.left:
                return
            if p.pc == len(p.code):
                return self.finish(p, "ended")
            op, arg = p.code[p.pc]
            p.pc += 1
            if op == "run":
                p.left = arg
            elif op == "sleep":
                heapq.heappush(self.alarms, (self.t + arg, p.num))
                return self.change(p, "blocked")
            elif op == "say":
                self.out.append(f"{self.t} {p.name}: {arg}")
            elif op == "prio":
                p.prio = arg
            elif op == "yield":
                return self.wake(p)
            elif op == "kill":
                o = self.byname[arg]
                if o is p:
                    return self.finish(p, "killed")
                if o.state != "ended":
                    self.kill(o)
            elif op == "lock":
                o = self.owner.get(arg)
                if o is p:
                    return self.finish(p, "killed")
                if o is not None:
                    self.waiting.setdefault(arg, []).append(p)
                    return self.change(p, "blocked")
                self.owner[arg] = p
                p.locks.append(arg)
            elif op == "unlock":
                if self.owner.get(arg) is not p:
                    return self.finish(p, "killed")
                self.release(p, arg)
            else:
                o = self.byname[arg]
                if o is p:
                    return self.finish(p, "killed")
                if o.state != "ended":
                    o.joiners.append(p)
                    return self.change(p, "blocked")

    def dispatch(self):
        while self.ready:
            p = min(self.ready, key=lambda x: (-self.priority(x), x.ticket))
            idle = [k for k, r in enumerate(self.cores) if r is None]
            if idle:
                k = p.last if p.last in idle else idle[0]
            else:
                low = min(self.cores, key=lambda x: (self.priority(x), -x.core))
                if self.priority(low) >= self.priority(p):
                    return
                k = low.core
                self.stop(low)
                self.change(low, "ready")
            self.change(p, "running")
            self.cores[k] = p
            p.core = p.last = k
            p.got += 1
            p.slice_end = self.t + self.q
            self.execute(p)

    def stop(self, p):
        """account for the part of the run that was done since p.since"""
        p.left -= self.t - p.since

    def run(self):
        while True:
            for k in range(self.ncores):
                p = self.cores[k]
                if p is None:
                    continue
                self.stop(p)
                # keep since up to date: the running time is booked here
                p.spent["running"] += self.t - p.since
                self.busy[k] += self.t - p.since
                p.since = self.t
                if p.left == 0:
                    self.execute(p)
                if p.state == "running" and self.t == p.slice_end:
                    self.wake(p)
            while self.alarms and self.alarms[0][0] == self.t:
                self.wake(self.procs[heapq.heappop(self.alarms)[1]])
            self.dispatch()
            times = [self.alarms[0][0]] if self.alarms else []
            times += [min(p.slice_end, self.t + p.left) for p in self.cores if p]
            if not times:
                break
            self.t = min(times)
        open_ = [p for p in self.procs if p.state != "ended"]
        if open_:
            self.out.append(f"{self.t} deadlock")
            for p in open_:
                self.change(p, p.state)
        for p in self.procs:
            s = p.spent
            end = "-" if p.end is None else p.end
            self.out.append(f"{p.name} {end} {s['running']} {s['ready']} {s['blocked']} {p.got}")
        for k, b in enumerate(self.busy):
            self.out.append(f"core {k} {b}")
        return "".join(x + "\n" for x in self.out)


def solve(data: str) -> str:
    return Sim(data).run()


if __name__ == "__main__":
    sys.stdout.write(solve(sys.stdin.read()))
