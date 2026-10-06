# Gerchik Signal Engine — Етап 0 (Фундамент)

Реалізація S0 за `TZ_Gerchik_v3_FINAL.md` (§7, S0). Алгоритмів торгівлі тут ще немає — лише основа,
на якій видно кожен крок: **дані → валідація → бар-бар'єр → `process_bar` → `bar_trace`/події → консоль/дашборд → `stage_check`**.

## Швидкий старт
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest                              # 43 тести (на синтетичних даних)

# демо без MT5 (синтетичні CSV у форматі EA — НЕ реальні котирування)
python main.py synth --out data_in --start 2026-08-03 --end 2026-09-30
python main.py replay --symbol EURUSD --from 2026-09-01 --to 2026-09-30 --data-dir data_in --trace-level full
python main.py explain EURUSD 2026.09.17T17:15 --data-dir data_in
python main.py console --replay 2026.09.17..2026.09.17 --max 5
python main.py check S0 --symbol EURUSD --data-dir data_in -v
python main.py dashboard
```

## З реальними даними
1. Налаштуйте inputs EA — `ea/README_inputs.md` (особливо `InpExportD1=true`, `InpBrokerGMTOffsetHours=0`, **`InpEnableExecutor=false`**).
2. У `config/settings.yaml` → `paths.data_dir` вкажіть теку `MQL5/Files`; звірте `symbols.*` (`pip_size`/`point_size`/`digits`, особливо XAUUSD).
3. `python main.py check S0` → валідатор: час, D1↔H1, неділя, OHLC/digits.
4. `python main.py replay --symbol EURUSD --from <рік-початок> --to <сьогодні>` — повний replay.
5. Для live-перевірок залиште `python main.py live` (стежить за файлами EA, пише `file_obs` і `bar_trace` у режимі paper) на ≥ 20 барів M15 і ≥ кількох оновлень H1/D1; потім `python main.py check S0`.
6. У вкладці **S0** дашборда: «Запустити автоперевірки» → коли все ✅, «Прийняти етап».

## Що в S0
| Модуль | Файли |
|---|---|
| Одиниці, час, коди причин, конфіг | `core/units.py`, `timeutil.py`, `reasons.py`, `config.py` |
| Дані: лоадер (debounce/retry), валідатор, H1→D1, неділя, бар-бар'єр, watcher | `data/*` |
| Єдиний `Pipeline.process_bar` + replay | `pipeline/pipeline.py`, `replay.py` |
| SQLite v2 (19 таблиць), події, `bar_trace`, JSONL | `store/*` |
| Інструменти | `tools/replay_cli`, `explain`, `live_console`, `stage_check`, `s0_live`, `make_synth_data` |
| Дашборд Stage Board (вкладки Огляд, S0–S8) | `dashboard/*` |
| Перевірки етапів §7.0 (повний перелік S0–S8) | `analytics/stagecheck.py` |

## DoD S0 → де перевіряється
| Вимога | Тест |
|---|---|
| replay місяця бар-за-баром пише `bar_trace` (1 бар = 1 слід) | `test_pipeline_s0::test_replay_month_one_trace_per_bar` |
| `explain` друкує повний ланцюжок S0–S8 | `test_explain_full_chain` |
| no-lookahead (P3) | `test_nolookahead_determinism::test_future_garbage_does_not_change_bar` |
| детермінізм і рестарт (P4) | `test_replay_twice_identical`, `test_mid_run_restart_same_result` |
| golden-тести одиниць піпс/пункт | `test_units.py` |
| бар-бар'єр, `DATA_LAG`, вихідні | `test_barrier_*`, `test_data_lag_event_in_pipeline`, `test_live_loop_new_bar_and_lag` |
| час/D1/неділя/OHLC/digits/обірваний файл | `test_validator.py` |
| `stage_check` і «Прийняти етап» | `test_stage_check.py` |
| дашборд на порожній і наповненій БД | `test_dashboard.py` |

## Припущення, які варто знати
- **Свіжість файлів:** `mtime` — час локальної ФС, закриття бару — серверний час. Зсув годинників оцінюється як медіана `mtime − закриття`, округлена до 15 хв (часові пояси кратні 15 хв); залишок і є «лаг». Якщо EA стабільно запізнюється більш ніж на ~7 хв, оцінка зсуву збивається.
- **`stages_enabled`:** реалізовано лише `S0`; «Прийняти етап» записує дозвіл на наступний етап, але він ввімкнеться, коли його код з'явиться (`pipeline.IMPLEMENTED_STAGES`).
- **Всі тести пройдено на синтетичних даних.** Автоперевірки, що потребують живого EA (свіжість, бар-бар'єр на 20 барах, D1↔H1 на вашому брокері, неділя), на ваших файлах ще не виконувались — їх запускаєте ви.
- **Швидкість:** replay ≈ 6 000 барів/с на синтетиці (≈ 1 хв на 15 років M15 одного символу; ціль §2.4 — < 10 хв).


python main.py dashboard
python main.py live


https://claude.ai/share/50a27925-68fa-416c-bb73-be1da7ffa784
