"""Requests per second of the polls service in four versions, written with care for each tool.

    python3 web/load.py        (inside the langbench-web-strong container; the client is written in Go)
    python3 web/load.py 50000  with another number of polls in the table
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent))
from paths import COMPILER, TASKS, ZEPTO
sys.path.insert(0, str(TASKS / "web-tasks"))
from webtest import Server
T = Path(tempfile.mkdtemp())
(T / "c").mkdir(); (T / "c/main.go").write_text('''package main
import ("bytes";"fmt";"io";"net/http";"os";"strings";"sync";"sync/atomic";"time")
func main() { // METHOD URL BODY TOKEN SECONDS
	tr := &http.Transport{MaxIdleConnsPerHost: 64}; c := &http.Client{Transport: tr}; var n, bad atomic.Int64; var wg sync.WaitGroup
	end := time.Now().Add(4 * time.Second); per := 1 << 60; if len(os.Args) > 5 { fmt.Sscan(os.Args[5], &per); per /= 32; end = end.Add(time.Hour) }
	for i := 0; i < 32; i++ { wg.Add(1); go func(w int) { defer wg.Done(); for k := 0; k < per && time.Now().Before(end); k++ {
		r, _ := http.NewRequest(os.Args[1], os.Args[2], bytes.NewReader([]byte(strings.ReplaceAll(os.Args[3], "#", fmt.Sprint(w*1000000+k))))); r.Header.Set("Authorization", "Bearer "+os.Args[4]); r.Header.Set("Content-Type", "application/json")
		x, e := c.Do(r); if e != nil { bad.Add(1); continue }; io.Copy(io.Discard, x.Body); x.Body.Close(); if x.StatusCode > 299 { bad.Add(1) } else { n.Add(1) } } }(i) }
	wg.Wait(); fmt.Println(n.Load()/4, bad.Load()) }''')
env = {**os.environ, "CGO_ENABLED": "0"}
subprocess.run(["go", "build", "-o", T / "client", T / "c/main.go"], check=True, env=env)
(T / "g").mkdir(); subprocess.run(f"cp /opt/webgo/go.* '{H}/sheets/polls/go/main.go' . && go build -o service main.go", shell=True, cwd=T / "g", check=True, env=env)
subprocess.run([COMPILER, "build", ZEPTO / "examples/polls.zepto", "-o", T / "zepto"], check=True)
for name, cmd in {"Zepto": [str(T / "zepto")], "Go": [str(T / "g/service")], "Django": ["python3", str(H / "sheets/polls/django/main.py")], "SQLModel": ["python3", str(H / "sheets/polls/sqlmodel/main.py")]}.items():
    s = Server(cmd).start(); cred = {"username": "alice", "password": "password1"}
    s.post("/register", json=cred); tok = s.post("/login", json=cred).json()["token"]; out = []
    poll = {"question": "What?", "options": ["yes", "no"]}
    rows = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
    subprocess.run([T / "client", "POST", f"http://127.0.0.1:{s.port}/polls", json.dumps({**poll, "question": "Question #"}), tok, str(rows)], check=True, capture_output=True)
    for what, m, p, b in (("list 20", "GET", "/polls?limit=20", ""), ("search", "GET", "/polls?q=777&limit=20", ""), ("page", "GET", "/polls/5/page", ""), ("create", "POST", "/polls", json.dumps({**poll, "question": "Q #"}))):
        n, bad = subprocess.run([T / "client", m, f"http://127.0.0.1:{s.port}{p}", b, tok], capture_output=True, text=True).stdout.split(); out.append(f"{what} {int(n):6}" + (f" ({bad} failed)" if bad != "0" else ""))
    kids = [int(x) for x in os.listdir("/proc") if x.isdigit()]
    rss = int(next(l for l in open(f"/proc/{s.proc.pid}/status") if l.startswith("VmRSS")).split()[1]) // 1024
    size = os.path.getsize(cmd[0]) // 1000000 if cmd[0][0] == "/" else 0
    print(f"{name:10}", "   ".join(out), f"   memory {rss} MB", f"program {size} MB" if size else "needs Python"); s.close()
