"""Закритий перелік reason_code (ТЗ §4.1 п.3). Код → (етап, людський опис). Нові коди — лише тут."""
from __future__ import annotations

OK = "OK"

REASONS: dict[str, tuple[str, str]] = {
    # --- S0: дані ---
    "DATA_LAG": ("S0", "HTF-файли (H1/D1) ще не містять закритих барів до цього моменту"),
    "DATA_INVALID": ("S0", "Бар не пройшов базову перевірку (OHLC/послідовність)"),
    "DATA_GAP": ("S0", "Розрив між сусідніми барами більший за допустимий"),
    "D1_NOT_MIDNIGHT": ("S0", "D1-бар не о 00:00 серверного часу (офсет EA ≠ 0?)"),
    "D1_WEEK_COUNT": ("S0", "Некоректна кількість D1-барів на тиждень"),
    "D1_H1_MISMATCH": ("S0", "D1 з EA розходиться з агрегацією H1"),
    # --- S1..S3 ---
    "LEVEL_NONE_NEAR": ("S1", "Поруч немає рівнів"),
    "LEVEL_FLOATING": ("S1", "Рівень «плаваючий» (пробитий понад ε)"),
    "BPU2_NOT_ADJACENT": ("S3", "БПУ2 не суміжний з БПУ1"),
    "BPU2_PIERCED": ("S3", "БПУ2 пробив рівень"),
    "BPU2_PARANORMAL": ("S3", "БПУ2 паранормальний бар"),
    "APPROACH_SQUEEZE": ("S3", "Поджатіє без вирівнювального бару"),
    "FIRST_HOUR": ("S3", "Перша година сесії"),
    "TREND_MISMATCH": ("S2", "Напрямок суперечить тренду"),
    "ZONE_MISMATCH": ("S2", "Напрямок суперечить зоні"),
    "ATR_LT_5_STOPS": ("S2", "ATR_D менший за 5 стопів"),
    "GAS_TANK_LOW": ("S2", "Запас ходу вичерпано"),
    "SL_TECH_TOO_WIDE": ("S3", "Технічний стоп ширший за допустимий"),
    "SL_LT_SPREAD": ("S3", "Стоп замалий відносно спреду"),
    "SPACE_LT_4R": ("S3", "Недостатньо простору до протилежного рівня"),
    "RR_LT_3": ("S3", "RR < 3"),
    # --- S5/S6 ---
    "DAILY_LIMIT": ("S5", "Денний ліміт ризику"),
    "CONSEC_LOSS_STOP": ("S5", "3 збитки поспіль — кінець дня"),
    "GROUP_LIMIT": ("S5", "Ліміт кореляційної групи"),
    "SESSION_BLOCK": ("S5", "Заблоковане сесійне вікно"),
    "BLACKOUT": ("S5", "Період blackout"),
    "ORDER_CANCELED_2STOPS": ("S3", "Заявку скасовано: бар закрився ≥2 стопів від неї"),
    "ORDER_EXPIRED": ("S3", "Термін заявки вийшов"),
    "NO_FILL": ("S3", "Заявка не заповнилась"),
    "EA_NOT_ACKED": ("S6", "EA не підтвердив наказ"),
    "AMBIGUOUS_CANDIDATES": ("S3", "Кілька рівнозначних кандидатів"),
    "ACTIVE_ORDER_EXISTS": ("S3", "Вже є активна заявка/позиція на символ"),
}


def is_valid(code: str | None) -> bool:
    return code is None or code == OK or code in REASONS


def describe(code: str) -> str:
    return REASONS[code][1] if code in REASONS else code
