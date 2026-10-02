"""Одиниці виміру (ТЗ §3.0). Правила — у піпсах/% ціни/частках ATR; «пункти» — лише для дзеркала параметрів EA."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolSpec:
    name: str
    point_size: float      # мінімальний крок ціни брокера (EA: _Point)
    pip_size: float        # піпс
    digits: int
    round_step: float      # «кругла відмітка» для бонусу σ (S1)
    sl_fixed_pips: float = 0.0

    @classmethod
    def from_config(cls, name: str, d: dict) -> "SymbolSpec":
        return cls(name=name, point_size=float(d["point_size"]), pip_size=float(d["pip_size"]),
                   digits=int(d["digits"]), round_step=float(d.get("round_step", 0.0)),
                   sl_fixed_pips=float(d.get("sl_fixed_pips", 0.0)))

    @property
    def pip_in_points(self) -> int:
        return int(round(self.pip_size / self.point_size))

    def pips_to_price(self, pips: float) -> float:
        return pips * self.pip_size

    def price_to_pips(self, dist: float) -> float:
        return dist / self.pip_size

    def points_to_price(self, points: float) -> float:
        return points * self.point_size

    def price_to_points(self, dist: float) -> float:
        return dist / self.point_size

    def points_to_pips(self, points: float) -> float:
        return points * self.point_size / self.pip_size

    def round_price(self, p: float) -> float:
        return round(p, self.digits)

    def ceil_to_pip(self, dist: float) -> float:
        """Округлення дистанції ВГОРУ до цілого піпса (14.76 → 15). Допуск 1e-9 проти float-шуму (18.000000000000004)."""
        n = math.ceil(dist / self.pip_size - 1e-9)
        return round(n * self.pip_size, self.digits)

    def decimals_ok(self, text: str) -> bool:
        """Чи має рядок ціни не більше `digits` знаків після крапки."""
        if "." not in text:
            return True
        return len(text.split(".", 1)[1]) <= self.digits
