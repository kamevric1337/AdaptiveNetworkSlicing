"""Run nr examples listed in contrib/nr/test/examples-to-run.py against the debug build.

Results go to <out_dir>/results.txt as one "STATUS seconds command" line per example.
"""
import concurrent.futures
import os
import shlex
import subprocess
import sys
import tempfile
import time

NS3 = os.path.expanduser("~/Projects/ns-3.48-debug")
LIST = os.path.join(NS3, "contrib/nr/test/examples-to-run.py")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(NS3, "testpy-output/nr-examples")
JOBS = int(sys.argv[2]) if len(sys.argv) > 2 else 4
TIMEOUT_S = 3600

ns = {}
exec(open(LIST).read(), ns)
# Like test.py at default fullness: skip entries tagged TAKES_FOREVER.
cmds = [e[0] for e in ns["cpp_examples"] if eval(e[1]) and "TAKES_FOREVER" not in e[3:]]
os.makedirs(OUT, exist_ok=True)
done = set()
results = os.path.join(OUT, "results.txt")
if os.path.exists(results):  # resume: skip already-finished commands
    done = {line.split(" ", 2)[2].rstrip("\n") for line in open(results)}


def run(cmd):
    name, *args = shlex.split(cmd)
    exe = os.path.join(NS3, "build/contrib/nr/examples", f"ns3.48-{name}-debug")
    t0 = time.time()
    if not os.path.exists(exe):  # optional examples (e.g. ns3-ai) are not built; test.py skips them too
        return "SKIP", 0, cmd
    with tempfile.TemporaryDirectory(dir=OUT) as cwd:
        try:
            p = subprocess.run([exe, *args], cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_S)
            status = "PASS" if p.returncode == 0 else f"FAIL({p.returncode})"
            if p.returncode != 0:
                with open(os.path.join(OUT, f"fail-{name}.log"), "a") as f:
                    f.write(f"$ {cmd}\n{p.stdout[-5000:]}\n{p.stderr[-5000:]}\n")
        except subprocess.TimeoutExpired:
            status = "TIMEOUT"
    return status, time.time() - t0, cmd


todo = [c for c in cmds if c not in done]
print(f"{len(cmds)} examples, {len(todo)} to run", flush=True)
with concurrent.futures.ThreadPoolExecutor(JOBS) as ex:
    for status, dt, cmd in ex.map(run, todo):
        with open(results, "a") as f:
            f.write(f"{status} {dt:.0f} {cmd}\n")
        print(status, f"{dt:.0f}s", cmd.split()[0], flush=True)
