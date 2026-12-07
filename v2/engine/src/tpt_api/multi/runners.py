"""Pelaksana job hitung berat di proses anak (Tahap 17b, SPEC §9.6). Modul ini sengaja ringan saat diimpor (engine
diimpor di dalam fungsi) agar proses anak cepat mulai; hasil = JSON model respons endpoint sinkron yang setara.

Jenis: `optimize` (OptimizeRequest → OptimizeResult), `solve` (WizardSolve → WizardSolveResult), `scenarios`
(ScenarioRequest → ScenarioResponse), `sensitivity` (SensRequest → SensResponse), `exercise_key` ({case_id, part} →
ExerciseKey). `sleep` hanya untuk test (VESPER_JOB_TEST=1).
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

#: batas waktu MILP maksimum di mode multi (detik); permintaan lebih besar dijepit
MAX_TIME_LIMIT = 120.0


def peak_mb() -> float | None:
    """Memori puncak proses ini (MB): PeakWorkingSetSize di Windows, ru_maxrss di Linux."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            psapi = ctypes.WinDLL("psapi")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return c.PeakWorkingSetSize / 2**20
            return None
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:  # noqa: BLE001
        return None


def normalize(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validasi payload sesuai jenis dan jepit batas waktu; hasil kanonik (dipakai untuk hash isi)."""
    if kind == "optimize":
        from tpt_engine.optimizer.service import OptimizeOptions, OptimizeRequest

        req = OptimizeRequest.model_validate(payload)
        o = req.options or OptimizeOptions()
        req.options = o.model_copy(update={"time_limit": min(o.time_limit, MAX_TIME_LIMIT)})
        return req.model_dump(mode="json")
    if kind == "solve":
        from tpt_engine.domain import Case

        case = Case.model_validate(payload["case"])
        tl = float(payload.get("time_limit", 60.0))
        if not 0 < tl <= 300:
            raise ValueError("time_limit harus 0 < t ≤ 300 s")
        return {"case": case.model_dump(mode="json"), "time_limit": min(tl, MAX_TIME_LIMIT)}
    if kind == "scenarios":
        from tpt_engine.scenario.compare import ScenarioRequest

        r = ScenarioRequest.model_validate(payload)
        return r.model_copy(update={"time_limit": min(r.time_limit, MAX_TIME_LIMIT)}).model_dump(mode="json")
    if kind == "sensitivity":
        from tpt_engine.scenario.sensitivity import SensRequest

        r2 = SensRequest.model_validate(payload)
        return r2.model_copy(update={"time_limit": min(r2.time_limit, MAX_TIME_LIMIT)}).model_dump(mode="json")
    if kind == "exercise_key":
        cid, part = str(payload.get("case_id", "")), payload.get("part")
        if not cid or "/" in cid or "\\" in cid or part not in ("A", "B"):
            raise ValueError("exercise_key butuh case_id contoh dan part A|B")
        return {"case_id": cid, "part": part}
    if kind == "sleep" and os.environ.get("VESPER_JOB_TEST") == "1":
        return {"seconds": float(payload.get("seconds", 1.0)), "fail": bool(payload.get("fail", False))}
    raise ValueError(f"jenis job '{kind}' tidak dikenal")


def run(kind: str, payload: dict[str, Any], cases_dir: str) -> str:
    """Jalankan job (di proses anak) → JSON hasil."""
    if kind == "optimize":
        from tpt_engine.optimizer.service import OptimizeOptions, OptimizeRequest, optimize_case

        req = OptimizeRequest.model_validate(payload)
        return optimize_case(req.case, req.options or OptimizeOptions()).model_dump_json()
    if kind == "solve":
        from tpt_engine.domain import Case
        from tpt_engine.template.wizard import solve

        return solve(Case.model_validate(payload["case"]), payload["time_limit"]).model_dump_json()
    if kind == "scenarios":
        from tpt_engine.scenario.compare import ScenarioRequest, evaluate_scenarios

        r = ScenarioRequest.model_validate(payload)
        return evaluate_scenarios(r.case, r.scenario_ids, include_active=r.include_active,
                                  time_limit=r.time_limit).model_dump_json()
    if kind == "sensitivity":
        from tpt_engine.scenario.sensitivity import SensRequest, sensitivity

        r2 = SensRequest.model_validate(payload)
        return sensitivity(r2.case, r2.scenario_id, r2.params, r2.kpis, time_limit=r2.time_limit).model_dump_json()
    if kind == "exercise_key":
        from pathlib import Path

        from tpt_engine.domain import load_case
        from tpt_engine.exercise import answer_key, exercise_path, load_exercise

        d = Path(cases_dir)
        ex = load_exercise(exercise_path(d, payload["case_id"]))
        return answer_key(ex, load_case(d / f"{payload['case_id']}.json"), payload["part"]).model_dump_json()
    if kind == "sleep":
        time.sleep(payload["seconds"])
        if payload.get("fail"):
            raise ValueError("job uji gagal")
        return json.dumps({"slept": payload["seconds"]})
    raise ValueError(f"jenis job '{kind}' tidak dikenal")


def child(kind: str, payload: dict[str, Any], cases_dir: str, conn: Any) -> None:
    """Entry proses anak: kirim ('ok', json, peak_mb) atau ('err', pesan, peak_mb) lewat pipe."""
    try:
        out = run(kind, payload, cases_dir)
        conn.send(("ok", out, peak_mb()))
    except (ValueError, KeyError) as e:  # galat data (pesan engine untuk pengguna)
        conn.send(("err", str(e), peak_mb()))
    except Exception as e:  # noqa: BLE001 — galat lain: detail hanya di log server, bukan ke pengguna
        import traceback

        traceback.print_exc()
        conn.send(("err", f"galat internal pekerja ({type(e).__name__}); hubungi admin bila berulang", peak_mb()))
    finally:
        conn.close()
