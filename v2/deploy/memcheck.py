"""Ukur memori puncak job hitung berat di proses anak (konteks pekerja yang sama dengan dispatcher: forkserver di Linux)
dan proses API (Tahap 18a). Dijalankan smoke.sh dari direktori rilis."""

import json
import time
from pathlib import Path

from tpt_api.multi import jobs, runners

if __name__ == "__main__":
    ctx = jobs.Dispatcher._ctx()
    print("konteks pekerja:", ctx.get_start_method())
    for name in ("k15-batam", "k21-gresik", "k24-palu"):
        case = json.loads(Path(f"cases/{name}.json").read_text(encoding="utf-8"))
        for kind, payload in (("optimize", runners.normalize("optimize", {"case": case})),
                              ("solve", runners.normalize("solve", {"case": case, "time_limit": 60}))):
            r, s = ctx.Pipe(duplex=False)
            t = time.perf_counter()
            p = ctx.Process(target=runners.child, args=(kind, payload, "cases", s))
            p.start()
            s.close()
            status, _, peak = r.recv()
            p.join()
            print(f"{name:11s} {kind:8s} {status} {time.perf_counter() - t:6.1f} s  puncak {peak or 0:6.1f} MB")
    from tpt_api.app import app  # noqa: F401 — ukur proses API setelah impor aplikasi

    print(f"proses API (impor app): {runners.peak_mb() or 0:.1f} MB")
