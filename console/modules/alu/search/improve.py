"""Repeated annealing: python improve.py PLACE SPEC OUT MINUTES [WORKERS SECONDS [START ...]]

Each round starts from one of the three best layouts so far and stays warm enough to change a
few parts. PLACE is the compiled place.cpp. OUT gets the best layout whenever it improves.
"""
import random
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path


def cost(text):
    lines = text.splitlines()
    return (sum(l.startswith("unplaced") for l in lines),
            float(lines[0].split()[1])) if lines else (99, 1e9)


def main(place, spec, out, minutes, workers=4, seconds=90, *start):
    seconds = int(seconds)
    out, end = Path(out), time.time() + 60 * float(minutes)
    pool = [((99, 1e9), Path(p).read_text()) for p in start]   # their cost may be for another SPEC
    work = Path(out.parent, out.name + ".tmp")
    work.mkdir(exist_ok=True)

    def anneal(n):
        base = random.choice(pool[:3])[1] if pool else ""
        begin = work / f"{n}.txt"
        begin.write_text(base)
        hot = random.choice([3, 5, 8, 11]) if base else 12
        args = [place, spec, str(random.randrange(10**6)), str(seconds), str(hot)] + [str(begin)] * bool(base)
        text = subprocess.run(args, capture_output=True, text=True, check=True).stdout
        begin.unlink()
        return text

    with ThreadPoolExecutor(int(workers)) as threads:
        jobs, n = set(), 0
        while time.time() < end or jobs:
            while len(jobs) < int(workers) and time.time() + seconds < end:
                jobs.add(threads.submit(anneal, n))
                n += 1
            if not jobs:
                break
            done, jobs = wait(jobs, return_when=FIRST_COMPLETED)
            for job in done:
                text = job.result()
                if not pool or cost(text) < pool[0][0]:
                    out.write_text(text)
                    print(round(end - time.time()), "s left:", *text.split("part")[0].split("\n"), flush=True)
                pool = sorted({*pool, (cost(text), text)})[:6]
    work.rmdir()


if __name__ == "__main__":
    main(*sys.argv[1:])
