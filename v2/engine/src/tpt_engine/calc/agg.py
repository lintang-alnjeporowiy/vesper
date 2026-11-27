"""§5.9 Agregasi & objektif (Tahap 8c).

Keputusan pengguna (2026-11-27):
- investasi masuk TC sebagai **beban modal tahunan** (anuitas modal): investasi I (nominal tahun bangun b, eskalasi bila
  diterapkan) → `I · (1 + r)^(lead − 1) · CRF(r, umur)` tiap tahun sejak tahun pakai `s = b + lead` sampai akhir
  horizon (bunga masa konstruksi dikapitalisasi; aset berumur < horizon dianggap diganti dengan biaya sama). Bagian
  setelah horizon tidak dihitung = nilai sisa implisit. PV beban modal ke th 0 = PV investasi bila s + umur − 1 ≤ T.
  (Excel K15: investasi th −1 & th 0 dibagi rata 20 tanpa bunga, tahap berikutnya nominal di tahun bangun; A31.)
- umur ekonomis per kategori aset (`params.economic_life`); O&M = porsi investasi terpasang per tahun
  (`params.om_rate_infra` / `om_rate_equipment`, bawaan 0 seperti Excel).
- NPV didiskon ke th 0: `Σ_t TC[t] / (1 + r)^t`, t = 1..T (= objektif bawaan).
- biaya bersama dialokasikan ke flow menurut pemakaian (SPEC §13 no. 9); flow hanya menanggung porsi terpakai
  (pemakaian / kapasitas terpasang), sisanya = kapasitas menganggur (tetap di TC & NPV, tidak masuk UC flow).
- unit cost per flow (satuan flow) dan per kelompok satuan (Rp/ton, Rp/TEU; A7); anuitas cara K15
  `PMT(r, T, Σ PV_UC)` dan levelized unit cost `Σ PV(biaya) / Σ PV(muatan)` (A33).

Seri agregasi berindeks tahun operasi: indeks 0 = tahun ke-1, panjang T.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

LifeKey = Literal["berth", "waterside", "storage", "pipeline", "handling", "yard_equipment", "trucks"]
OmKind = Literal["infra", "equipment"]


@dataclass
class Asset:
    """Satu item investasi (variabel `invest.*` × kunci) dan grup pemakaian tempat bebannya dialokasikan."""

    var: str
    key: str
    life: LifeKey
    om: OmKind
    group: str
    cost: dict[int, float] = field(default_factory=dict)  # tahun bangun → nominal, Rp


def crf(rate: float, n: int) -> float:
    """Capital recovery factor: r / (1 − (1 + r)^−n); 1/n bila r = 0."""
    if rate == 0:
        return 1.0 / n
    return rate / (1.0 - (1.0 + rate) ** -n)


def capital_charge(cost: Mapping[int, float], lead: int, rate: float, life: int, years: int) -> list[float]:
    """Beban modal per tahun operasi t = 1..T: Σ_b I_b · (1 + r)^(lead − 1) · CRF(r, umur) untuk b + lead ≤ t."""
    out = [0.0] * years
    k = (1.0 + rate) ** (lead - 1) * crf(rate, life)
    for b, inv in cost.items():
        for t in range(max(1, b + lead), years + 1):
            out[t - 1] += inv * k
    return out


def om_cost(cost: Mapping[int, float], lead: int, rate: float, years: int) -> list[float]:
    """O&M per tahun operasi: porsi `rate` × investasi nominal yang sudah dipakai (b + lead ≤ t)."""
    return [rate * sum(v for b, v in cost.items() if b + lead <= t) for t in range(1, years + 1)]


def installed(adds: Mapping[int, float], lead: int, years: int) -> list[float]:
    """Kapasitas terpasang per tahun operasi dari penambahan per tahun bangun (dipakai sejak b + lead)."""
    return [sum(v for b, v in adds.items() if b + lead <= t) for t in range(1, years + 1)]


def shares(need: Sequence[float], capacity: Sequence[float],
           weights: Mapping[str, Sequence[float]]) -> tuple[dict[str, list[float]], list[float]]:
    """Porsi beban grup per flow dan porsi menganggur per tahun. Porsi terpakai u = min(1, kebutuhan / kapasitas);
    flow f menanggung u · w_f / Σ w (w = berth-days atau arus Q), sisanya 1 − Σ porsi = kapasitas menganggur."""
    n = len(capacity)
    out = {f: [0.0] * n for f in weights}
    idle = [1.0] * n
    for t in range(n):
        tot = sum(w[t] for w in weights.values())
        if capacity[t] <= 0 or tot <= 0:
            continue
        used = min(1.0, need[t] / capacity[t])
        for f, w in weights.items():
            out[f][t] = used * w[t] / tot
        idle[t] = 1.0 - used
    return out, idle


def unit_cost(cost: Sequence[float], volume: Sequence[float]) -> list[float]:
    """Biaya / muatan per tahun (0 bila tidak ada muatan)."""
    return [c / d if d > 0 else 0.0 for c, d in zip(cost, volume, strict=True)]


def discounted(seq: Sequence[float], rate: float) -> list[float]:
    """Nilai tahun t (indeks 0 = th 1) didiskon ke th 0: x_t / (1 + r)^t."""
    return [x / (1.0 + rate) ** (i + 1) for i, x in enumerate(seq)]


def npv(seq: Sequence[float], rate: float) -> float:
    """Σ_t x_t / (1 + r)^t, t = 1..T."""
    return sum(discounted(seq, rate))


def annuity(pv: float, rate: float, n: int) -> float:
    """PMT(r, n, PV) dengan tanda positif (Excel: −PMT(r, n, PV))."""
    return pv * crf(rate, n)


def levelized(cost: Sequence[float], volume: Sequence[float], rate: float) -> float:
    """Levelized unit cost: Σ PV(biaya) / Σ PV(muatan) (0 bila tanpa muatan)."""
    d = npv(volume, rate)
    return npv(cost, rate) / d if d > 0 else 0.0
