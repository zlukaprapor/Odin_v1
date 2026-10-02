//+------------------------------------------------------------------+
//|                                DataExporter_TradeExecutor.mq5    |
//|    Об'єднаний робот: Експорт OHLCV в CSV + Виконання угод з CSV  |
//|    TradeExecutor ПЕРЕРОБЛЕНИЙ під Gerchik-бота (Modules 0-10):   |
//|    формат наказу — ГОТОВІ entry/SL/TP ціни, а не ATR-множники.  |
//+------------------------------------------------------------------+
/*
  1. ЕКСПОРТ ДАНИХ (Data Exporter) — БЕЗ ЗМІН відносно оригіналу:
     • InpSymbol           : Торгова пара (якщо порожньо — береться символ з графіка).
     • InpEnableExporter   : true = експортувати свічки у CSV для Python; false = вимкнено.
     • InpExportM1...MN1   : Перемикачі таймфреймів, які потрібно зберігати у CSV.
     • InpDateFrom/DateTo  : За які дати брати історію цін (за замовчуванням з 2000 року).
     • InpMaxBars          : Ліміт кількості свічок у файлі (0 = завантажити всю історію).
     • InpUseFixedInterval : false = оновлювати CSV при закритті бару; true = за таймером.

  2. ТОРГІВЛЯ (Trade Executor) — ПЕРЕРОБЛЕНО під Gerchik-бота (execution/broker.py):
     • Формат CSV ({symbol}_order.csv, 10 колонок):
           symbol,bar_time,direction,entry_price,stop_loss,take_profit,
           ml_probability,tau,signal_type,rr
       direction: 1=LONG, -1=SHORT. entry_price/stop_loss/take_profit —
       КОНКРЕТНІ ціни з Python (Module 5: TP часто прив'язаний до H1-рівня,
       не до ATR-множника) — EA НЕ перераховує їх сам, лише перевіряє, чи
       ринкова ціна не відійшла задалеко від запланованого entry_price
       (InpMaxEntryDriftPoints) до моменту виконання.
     • ВІДСУТНІЙ "trade_flag=false / neutral" рядок: на відміну від
       старого формату, де Python писав рядок КОЖЕН цикл (навіть коли
       нема сигналу), execution/broker.py (Module 10) пише файл ЛИШЕ коли
       DecisionEngine.accepted=True. "Нема нового наказу" = файл просто не
       оновлюється — тому InpCloseOnNeutralSignal із старої версії
       ПРИБРАНО (нема на що реагувати); InpCloseOnOppositeSignal лишився
       як запобіжник другого рівня.
     • InpEnableExecutor   : true = автоторгівля увімкнена; false = тільки експорт даних.
     • InpOrderFileName    : Назва CSV з наказами Python (порожньо = SYMBOL_order.csv).
     • InpMagic            : Унікальний номер бота.
     • InpMaxSpreadPoints  : Блокування входу, якщо спред занадто великий (в поінтах).
     • InpMaxEntryDriftPoints : Макс. відхилення поточної ціни від entry_price з наказу.
     • InpMaxDecisionAgeMin: Максимальний "вік" наказу в хвилинах.
     • InpDryRun           : Демо-режим (true = лише логувати, без реальних угод).
     • InpAllowMultiplePositions : Дозволити більше 1 відкритої угоди одночасно.
     • Кожен InpCheckIntervalSec EA також пише {symbol}_status.json (WriteStatusFile) —
       чи є зараз реальна відкрита позиція. Python (execution/runner.py:
       PositionTracker.sync_from_ea) читає цей файл і синхронізує свій
       локальний прапорець: раніше нічого не повідомляло Python, коли
       позиція закривалась, і бот переставав слати нові накази назавжди
       після першої угоди.
     • InpUseBreakeven за замовчуванням FALSE — Module 9 (decision/trade_manager.py)
       на реальних XAUUSD-даних показав, що беззбиток після +1R ЗНИЖУЄ
       expectancy (138.0R → 91.7R: частина "врятованих" угод все одно
       дійшла б до TP). Вмикай свідомо, а не за замовчуванням.
*/
#property copyright "QuantBot Combined — Gerchik TradeExecutor"
#property version   "3.01"
#property strict

#include <Trade\Trade.mqh>

//════════════════════════════════════════════════════════════════════
// 1. ЗАГАЛЬНІ НАЛАШТУВАННЯ
//════════════════════════════════════════════════════════════════════
input group "═════════ 1. ЗАГАЛЬНІ НАЛАШТУВАННЯ ═════════";
input string InpSymbol                  = "";           // Торгова пара (порожньо = поточний графік)

//════════════════════════════════════════════════════════════════════
// 2. НАЛАШТУВАННЯ DATA EXPORTER (Збереження цін у CSV) — БЕЗ ЗМІН
//════════════════════════════════════════════════════════════════════
input group "═════════ 2. DATA EXPORTER (Експорт даних у CSV) ═════════";
input bool   InpEnableExporter          = true;        // [Експорт] Увімкнути модуль експорту даних
input bool   InpExportM1                = false;        // [ТФ] Експортувати M1 (1 хвилина)
input bool   InpExportM5                = false;        // [ТФ] Експортувати M5 (5 хвилин)
input bool   InpExportM15               = true;         // [ТФ] Експортувати M15 (15 хвилин)
input bool   InpExportM30               = false;        // [ТФ] Експортувати M30 (30 хвилин)
input bool   InpExportH1                = true;         // [ТФ] Експортувати H1 (1 година)
input bool   InpExportH4                = false;        // [ТФ] Експортувати H4 (4 години)
input bool   InpExportD1                = true;        // [ТФ] Експортувати D1 (1 день)
input bool   InpExportW1                = false;        // [ТФ] Експортувати W1 (1 тиждень)
input bool   InpExportMN1               = false;        // [ТФ] Експортувати MN1 (1 місяць)

input group "═════════ Часовий пояс сервера брокера ═════════";
input int    InpBrokerGMTOffsetHours    = 0;             // Поточний офсет сервера від GMT/UTC, годин (0 = сервер вже в UTC; онови вручну, коли брокер перемикає літній/зимовий час)

input string InpDateFrom                = "2000.01.01"; // Дата початку історії цін (РРРР.ММ.ДД)
input string InpDateTo                  = "";           // Дата кінця історії (порожньо = до сьогодні)
input int    InpMaxBars                 = 0;            // Макс. свічок у CSV (0 = вивантажити всі)
input bool   InpExportOnInit            = true;         // Експортувати дані одразу при запуску бота
input bool   InpUseFixedInterval        = false;        // Оновлювати CSV чітко за таймером (не по бару)
input int    InpFixedIntervalSec        = 3600;         // Інтервал оновлення CSV у секундах (якщо вище true)
input bool   InpShowAlerts              = false;        // Показувати сповіщення (Alert) при оновленні CSV

//════════════════════════════════════════════════════════════════════
// 3. НАЛАШТУВАННЯ TRADE EXECUTOR — ПЕРЕРОБЛЕНО під Gerchik-бота
//════════════════════════════════════════════════════════════════════
input group "═════════ 3. TRADE EXECUTOR (Торгівля по CSV від Gerchik-бота) ═════════";
input bool   InpEnableExecutor          = false;         // [Торгівля] Увімкнути модуль автоторгівлі
input string InpOrderFileName           = "";           // Файл наказів від Python (порожньо = СИМВОЛ_order.csv)
input int    InpMagic                   = 990002;       // Magic Number (унікальний ID ордерів бота) — ЗМІНЕНО, щоб не змішувати позиції зі старим EA
input double InpRiskPercent             = 1.0;          // % балансу на угоду (лот рахується від дистанції SL з наказу)
input double InpMinLot                  = 0.0;          // 0 = взяти з SYMBOL_VOLUME_MIN
input double InpMaxLot                  = 0.0;          // 0 = без верхньої межі (крім брокерського максимуму)
input int    InpMaxSpreadPoints         = 300;          // Захист від високого спреду (в поінтах)
input int    InpMaxEntryDriftPoints     = 150;          // Захист: макс. відхилення поточної ціни від entry_price з наказу (в поінтах)
input int    InpCheckIntervalSec        = 15;           // Інтервал перевірки CSV / менеджменту позиції (сек)
input int    InpMaxDecisionAgeMin       = 60;           // Макс. вік наказу в хвилинах (M15 = 15-30, будь запас на InpCheckIntervalSec)
input bool   InpDryRun                  = false;        // true = тільки логувати, ордери не відправляти
input bool   InpAllowMultiplePositions  = false;        // false = 1 позиція на символ з цим Magic

input group "═════════ 4. АВТОМАТИЧНЕ ЗАКРИТТЯ ═════════";
input bool   InpCloseOnOppositeSignal   = true;         // Закрити при наказі протилежного напрямку (запобіжник — Python вже не мав би слати новий наказ, поки позиція відкрита)
input int    InpTimeStopMinutes         = 0;            // Закрити якщо позиція відкрита довше N хв (0=вимкнено; Module 7 вже враховує max_bars у власному TIMEOUT-виході через SL/TP, це додатковий страховий ліміт)

input group "═════════ 5. БЕЗЗБИТКОВІСТЬ ТА ТРЕЙЛІНГ (вимкнено за замовчуванням — див. коментар угорі файлу) ═════════";
input bool   InpUseBreakeven            = false;        // Перенести SL в беззбиток після профіту — ВИМКНЕНО за замовчуванням (Module 9: знижує expectancy на реальних даних)
input double InpBreakevenTriggerPoints  = 200;          // Профіт (в поінтах) для спрацювання беззбитку
input double InpBreakevenBufferPoints   = 0;            // Буфер понад точку входу (в поінтах) — 0 = точний беззбиток, як у decision/trade_manager.py
input bool   InpUseTrailingStop         = false;        // Увімкнути трейлінг-стоп (не тестувалось у Module 9 — вимкнено за замовчуванням)
input double InpTrailingStartPoints     = 300;          // Профіт (в поінтах), з якого починається трейлінг
input double InpTrailingStepPoints      = 100;          // Дистанція трейлінгу від ціни (в поінтах)

//════════════════════════════════════════════════════════════════════
// ВНУТРІШНІ ЗМІННІ ТА СТРУКТУРИ
//════════════════════════════════════════════════════════════════════
CTrade   trade;
string   g_symbol = "";

#define N_TF 9
ENUM_TIMEFRAMES g_tfList[N_TF];
bool            g_tfEnabled[N_TF];
datetime        g_lastBarTime[N_TF];

string   g_last_processed_bar_time = "";

// Order — заміна старої Decision: усі ціни ВЖЕ готові з Python
// (execution/broker.py, Module 10), EA їх НЕ перераховує.
struct Order
{
   string symbol;
   string bar_time;
   int    direction;        // 1 = LONG, -1 = SHORT
   double entry_price;      // запланована ціна входу (Python, момент прийняття рішення)
   double stop_loss;        // АБСОЛЮТНА ціна SL
   double take_profit;      // АБСОЛЮТНА ціна TP (часто = рівень з Module 2, не ATR-множник)
   double ml_probability;
   double tau;
   string signal_type;      // rebound / breakout / false_breakout_1bar / ...
   double rr;
};

//+------------------------------------------------------------------+
//| Expert Initialization Function                                   |
//+------------------------------------------------------------------+
int OnInit()
{
   g_symbol = (InpSymbol == "") ? _Symbol : InpSymbol;

   // ── Ініціалізація DataExporter (без змін) ───────────────────────
   if(InpEnableExporter)
   {
      g_tfList[0] = PERIOD_M1;  g_tfEnabled[0] = InpExportM1;
      g_tfList[1] = PERIOD_M5;  g_tfEnabled[1] = InpExportM5;
      g_tfList[2] = PERIOD_M15; g_tfEnabled[2] = InpExportM15;
      g_tfList[3] = PERIOD_M30; g_tfEnabled[3] = InpExportM30;
      g_tfList[4] = PERIOD_H1;  g_tfEnabled[4] = InpExportH1;
      g_tfList[5] = PERIOD_H4;  g_tfEnabled[5] = InpExportH4;
      g_tfList[6] = PERIOD_D1;  g_tfEnabled[6] = InpExportD1;
      g_tfList[7] = PERIOD_W1;  g_tfEnabled[7] = InpExportW1;
      g_tfList[8] = PERIOD_MN1; g_tfEnabled[8] = InpExportMN1;

      int n_enabled = 0;
      string tf_names = "";
      for(int i = 0; i < N_TF; i++)
      {
         if(g_tfEnabled[i])
         {
            n_enabled++;
            tf_names += TimeframeToString(g_tfList[i]) + " ";
         }
      }

      if(n_enabled == 0)
         Print("[DataExporter] Увага: жоден ТФ не вибрано для експорту.");
      else
         Print("[DataExporter] Запущено. Символ=", g_symbol, " ТФ=[ ", tf_names, "]");

      for(int i = 0; i < N_TF; i++)
      {
         if(!g_tfEnabled[i]) continue;

         bool ok = true;
         if(InpExportOnInit)
            ok = DoExport(g_tfList[i]);

         g_lastBarTime[i] = ok ? iTime(g_symbol, g_tfList[i], 0) : 0;
      }
   }

   // ── Ініціалізація TradeExecutor ───────────────────────────────
   if(InpEnableExecutor)
   {
      trade.SetExpertMagicNumber(InpMagic);
      trade.SetDeviationInPoints(50);

      Print("[TradeExecutor:Gerchik] Старт для ", g_symbol, " | Magic=", InpMagic,
            " | Risk=", InpRiskPercent, "% | DryRun=", InpDryRun,
            " | MaxEntryDrift=", InpMaxEntryDriftPoints, "pts",
            " | CloseOnOpposite=", InpCloseOnOppositeSignal,
            " | TimeStopMin=", InpTimeStopMinutes,
            " | Breakeven=", InpUseBreakeven,
            " | Trailing=", InpUseTrailingStop);

      CheckAndTrade();
      WriteStatusFile();  // НОВЕ — статус доступний Python одразу, не чекаючи першого InpCheckIntervalSec
   }

   if(!EventSetTimer(1))
   {
      Print("[CombinedEA] Помилка встановлення таймера. Err=", GetLastError());
      return(INIT_FAILED);
   }

   return(INIT_SUCCEEDED);
}

//+------------------------------------------------------------------+
//| Expert Deinitialization Function                                 |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   EventKillTimer();
}

//+------------------------------------------------------------------+
//| Expert Tick Function                                             |
//+------------------------------------------------------------------+
void OnTick() {}

//+------------------------------------------------------------------+
//| Expert Timer Function                                            |
//+------------------------------------------------------------------+
void OnTimer()
{
   datetime now = TimeCurrent();

   // ── 1. Обробка DataExporter (без змін) ─────────────────────────
   if(InpEnableExporter)
   {
      if(InpUseFixedInterval)
      {
         static datetime last_fixed_export = 0;
         if(now - last_fixed_export >= InpFixedIntervalSec)
         {
            last_fixed_export = now;
            for(int i = 0; i < N_TF; i++)
               if(g_tfEnabled[i])
                  DoExport(g_tfList[i]);
         }
      }
      else
      {
         for(int i = 0; i < N_TF; i++)
         {
            if(!g_tfEnabled[i]) continue;

            datetime curBarTime = iTime(g_symbol, g_tfList[i], 0);
            if(curBarTime != g_lastBarTime[i] && curBarTime != 0)
            {
               Print("[DataExporter] ", g_symbol, " ", TimeframeToString(g_tfList[i]),
                     ": новий бар ", TimeToString(curBarTime), " → оновлюю CSV");
               if(DoExport(g_tfList[i]))
                  g_lastBarTime[i] = curBarTime;
            }
         }
      }
   }

   // ── 2. Обробка TradeExecutor ───────────────────────────────────
   if(InpEnableExecutor)
   {
      static datetime last_executor_check = 0;
      if(now - last_executor_check >= InpCheckIntervalSec)
      {
         last_executor_check = now;
         ManageOpenPosition();
         CheckAndTrade();
         WriteStatusFile();  // НОВЕ — читає Python PositionTracker.sync_from_ea()
      }
   }
}

//+------------------------------------------------------------------+
//| Chart Event Function                                             |
//+------------------------------------------------------------------+
void OnChartEvent(const int id, const long& lparam,
                  const double& dparam, const string& sparam)
{
   if(InpEnableExporter && id == CHARTEVENT_KEYDOWN && lparam == 'E')
   {
      Print("[DataExporter] Ручне оновлення за клавішею 'E'...");
      for(int i = 0; i < N_TF; i++)
         if(g_tfEnabled[i])
            DoExport(g_tfList[i]);
   }
}

//════════════════════════════════════════════════════════════════════
// МЕТОДИ DATA EXPORTER (без змін)
//════════════════════════════════════════════════════════════════════
bool DoExport(ENUM_TIMEFRAMES tf)
{
   string sym     = g_symbol;
   string tf_name = TimeframeToString(tf);
   string fname   = sym + "_" + tf_name + ".csv";

   datetime dt_from = StringToTime(InpDateFrom);
   datetime dt_to   = (InpDateTo == "") ? TimeCurrent() : StringToTime(InpDateTo);

   if(dt_from == 0)
   {
      Print("[DataExporter] Помилка: невірна дата початку '", InpDateFrom, "'");
      return(false);
   }

   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int copied = CopyRates(sym, tf, dt_from, dt_to, rates);

   // Офсет серверного часу брокера відносно справжнього GMT/UTC — беремо з
   // input-параметра (ручне налаштування надійніше за авто-детект: той
   // залежить від таймзони ОС/Windows, яка на VPS часто виставлена невірно
   // або взагалі як UTC, через що офсет "поїде"). Python (data/loader.py)
   // читає колонку datetime як UTC — якщо тут лишити сирий серверний час
   // брокера (типово GMT+2/+3, ще й з переходом на літній/зимовий),
   // усі бари в CSV будуть систематично зсунуті на цей офсет відносно
   // реального UTC-часу, яким живе решта пайплайну (StaleDataError,
   // межі M15/H1-барів, порівняння з TimeCurrent() у execution/runner.py).
   int broker_gmt_offset = InpBrokerGMTOffsetHours * 3600;

   if(copied <= 0)
   {
      Print("[DataExporter] ", sym, " ", tf_name, ": CopyRates повернув 0. Err=", GetLastError());
      return(false);
   }

   int period_sec = PeriodSeconds(tf);
   if(copied > 0 && period_sec > 0 && rates[copied - 1].time + period_sec > TimeCurrent())
   {
      copied--;
      if(copied <= 0)
      {
         Print("[DataExporter] ", sym, " ", tf_name, ": немає закритого бару — пропуск.");
         return(false);
      }
   }

   int total = copied;
   int start = 0;
   if(InpMaxBars > 0 && copied > InpMaxBars)
   {
      start = copied - InpMaxBars;
      total = InpMaxBars;
   }

   int fh = FileOpen(fname, FILE_WRITE | FILE_CSV | FILE_ANSI, ",");
   if(fh == INVALID_HANDLE)
   {
      Print("[DataExporter] ", sym, " ", tf_name, ": помилка файлу: ", GetLastError());
      return(false);
   }

   int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   FileWrite(fh, "datetime","open","high","low","close","tick_volume","spread","real_volume");

   for(int i = start; i < start + total; i++)
   {
      datetime utc_time = rates[i].time - broker_gmt_offset; // сервер-час брокера -> справжній UTC
      string dt = TimeToString(utc_time, TIME_DATE | TIME_MINUTES);
      StringReplace(dt, " ", "T");
      FileWrite(fh,
         dt,
         DoubleToString(rates[i].open,  digits),
         DoubleToString(rates[i].high,  digits),
         DoubleToString(rates[i].low,   digits),
         DoubleToString(rates[i].close, digits),
         IntegerToString(rates[i].tick_volume),
         IntegerToString(rates[i].spread),
         IntegerToString(rates[i].real_volume)
      );
   }

   FileClose(fh);

   string full_path = TerminalInfoString(TERMINAL_DATA_PATH) + "\\MQL5\\Files\\" + fname;
   Print("[DataExporter] ", sym, " ", tf_name, ": збережено ", total, " барів → ", full_path);

   if(InpShowAlerts)
      Alert("DataExporter оновлено!\n", sym, " ", tf_name, "\nБарів: ", IntegerToString(total));

   return(true);
}

string TimeframeToString(ENUM_TIMEFRAMES tf)
{
   switch(tf)
   {
      case PERIOD_M1:  return("M1");
      case PERIOD_M5:  return("M5");
      case PERIOD_M15: return("M15");
      case PERIOD_M30: return("M30");
      case PERIOD_H1:  return("H1");
      case PERIOD_H4:  return("H4");
      case PERIOD_D1:  return("D1");
      case PERIOD_W1:  return("W1");
      case PERIOD_MN1: return("MN1");
      default:         return("UNK");
   }
}

//════════════════════════════════════════════════════════════════════
// МЕТОДИ TRADE EXECUTOR — ПЕРЕРОБЛЕНО під Gerchik-бота
//════════════════════════════════════════════════════════════════════

// Читає {symbol}_order.csv (execution/broker.py: CSV_COLUMNS, 10 полів,
// суворий порядок). Повертає false, якщо файл ще не з'явився/порожній —
// ЦЕ НОРМАЛЬНИЙ стан ("нема наказу цього циклу"), не помилка.
bool ReadOrderCsv(string fname, Order &ord)
{
   int fh = FileOpen(fname, FILE_READ | FILE_CSV | FILE_ANSI, ",");
   if(fh == INVALID_HANDLE)
      return(false);

   // заголовок — 10 колонок
   for(int i = 0; i < 10 && !FileIsEnding(fh); i++)
      FileReadString(fh);

   if(FileIsEnding(fh))
   {
      FileClose(fh);
      Print("[TradeExecutor:Gerchik] ", fname, ": файл порожній або відсутній рядок даних");
      return(false);
   }

   ord.symbol         = FileReadString(fh);
   ord.bar_time       = FileReadString(fh);
   ord.direction      = (int)StringToInteger(FileReadString(fh));
   ord.entry_price    = StringToDouble(FileReadString(fh));
   ord.stop_loss      = StringToDouble(FileReadString(fh));
   ord.take_profit    = StringToDouble(FileReadString(fh));
   ord.ml_probability = StringToDouble(FileReadString(fh));
   ord.tau            = StringToDouble(FileReadString(fh));
   ord.signal_type    = FileReadString(fh);
   ord.rr              = StringToDouble(FileReadString(fh));

   FileClose(fh);
   return(true);
}

datetime ParseBarTime(string s)
{
   string tmp = s;
   StringReplace(tmp, "T", " ");
   return(StringToTime(tmp));
}

ulong FindOpenPositionTicket()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != g_symbol) continue;
      if((int)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      return(ticket);
   }
   return(0);
}

bool HasOpenPosition()
{
   return(FindOpenPositionTicket() != 0);
}

// НОВЕ: статус-файл для Python (PositionTracker.sync_from_ea() у
// execution/runner.py). Раніше Python дізнавався про НОВУ позицію (коли
// сам слав наказ), але НІЯК не дізнавався, коли позиція закривалась —
// PositionTracker думав, що вона відкрита назавжди, і переставав слати
// нові накази для символу. Цей файл — джерело правди: EA дивиться на
// РЕАЛЬНІ позиції в терміналі (FindOpenPositionTicket), а не на те, що
// сам колись відправив.
void WriteStatusFile()
{
   string fname = g_symbol + "_status.json";

   ulong  ticket  = FindOpenPositionTicket();
   bool   is_open = (ticket != 0);
   string opened_at = "";
   if(is_open && PositionSelectByTicket(ticket))
      opened_at = TimeToString((datetime)PositionGetInteger(POSITION_TIME), TIME_DATE | TIME_SECONDS);

   int fh = FileOpen(fname, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(fh == INVALID_HANDLE)
   {
      Print("[TradeExecutor:Gerchik] Не вдалось записати статус-файл ", fname, " Err=", GetLastError());
      return;
   }
   FileWriteString(fh, StringFormat(
      "{\"symbol\":\"%s\",\"position_open\":%s,\"ticket\":%I64u,\"opened_at\":\"%s\",\"updated_at\":\"%s\"}",
      g_symbol, is_open ? "true" : "false", ticket, opened_at,
      TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS)));
   FileClose(fh);
}

bool CloseTicket(ulong ticket, string reason)
{
   if(!PositionSelectByTicket(ticket))
   {
      Print("[TradeExecutor:Gerchik] CloseTicket: не вдалось вибрати позицію ", ticket);
      return(false);
   }

   double profit = PositionGetDouble(POSITION_PROFIT);
   Print("[TradeExecutor:Gerchik] Закриття позиції ", ticket, " | Причина: ", reason,
         " | Профіт: ", DoubleToString(profit, 2));

   if(InpDryRun)
   {
      Print("[TradeExecutor:Gerchik] DRY RUN — позицію ", ticket, " НЕ закрито (симуляція)");
      return(true);
   }

   bool ok = trade.PositionClose(ticket);
   if(!ok)
      Print("[TradeExecutor:Gerchik] Помилка закриття позиції ", ticket, ": ", trade.ResultRetcodeDescription());

   return(ok);
}

bool IsOppositeDirection(ulong ticket, int direction)
{
   if(!PositionSelectByTicket(ticket))
      return(false);

   long pos_type = PositionGetInteger(POSITION_TYPE);
   if(pos_type == POSITION_TYPE_BUY  && direction == -1) return(true);
   if(pos_type == POSITION_TYPE_SELL && direction ==  1) return(true);
   return(false);
}

// Розмір лоту рахуємо від РЕАЛЬНОЇ дистанції SL з наказу (entry_price -
// stop_loss), а НЕ від ATR — SizedPlan.position_size з Python (Module 6)
// свідомо НЕ передається через CSV: та оцінка спиралась на припущену
// (backtest'ову) суму рахунку, тоді як лот тут рахується від ЖИВОГО
// балансу через InpRiskPercent — це коректніше для реальної торгівлі
// незалежно від того, яку суму рахунку Python "думав" при бектесті.
double CalcLotSize(double sl_distance_price)
{
   double balance    = AccountInfoDouble(ACCOUNT_BALANCE);
   double risk_money = balance * InpRiskPercent / 100.0;

   double tick_size  = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_SIZE);
   double tick_value = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_VALUE);
   if(tick_size <= 0 || tick_value <= 0 || sl_distance_price <= 0)
   {
      Print("[TradeExecutor:Gerchik] Помилка: некоректні параметри тика/відстані SL");
      return(0.0);
   }

   double money_per_price_unit = tick_value / tick_size;
   double raw_lot = risk_money / (sl_distance_price * money_per_price_unit);

   double lot_step = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_STEP);
   double lot_min  = (InpMinLot > 0) ? InpMinLot : SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MIN);
   double lot_max  = (InpMaxLot > 0) ? InpMaxLot : SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MAX);

   double lot = MathFloor(raw_lot / lot_step) * lot_step;
   lot = MathMax(lot, lot_min);
   lot = MathMin(lot, lot_max);

   return(NormalizeDouble(lot, 2));
}

void CheckAndTrade()
{
   string fname = (InpOrderFileName == "") ? (g_symbol + "_order.csv") : InpOrderFileName;

   Order ord;
   if(!ReadOrderCsv(fname, ord))
      return;  // нема наказу цього циклу — нормально, не помилка

   if(ord.symbol != g_symbol)
   {
      Print("[TradeExecutor:Gerchik] Помилка: символ файлу (", ord.symbol, ") != ", g_symbol);
      return;
   }

   if(ord.bar_time == g_last_processed_bar_time)
      return;  // той самий наказ, що вже обробили (dedup — той самий bar_time)

   // ── Безпечне закриття по протилежному наказу (запобіжник) ───────
   // Python (decision/decision_engine.py + PositionTracker, Module 10)
   // не мав би слати новий наказ, поки позиція відкрита — але процеси
   // Python/MT5 незалежні, тож лишаємо цю перевірку як другий рубіж.
   ulong open_ticket = FindOpenPositionTicket();
   if(open_ticket != 0 && InpCloseOnOppositeSignal && IsOppositeDirection(open_ticket, ord.direction))
   {
      CloseTicket(open_ticket, "Наказ протилежного напрямку");
      open_ticket = 0;
   }

   // 1. Захист від застарілих наказів
   datetime bar_dt = ParseBarTime(ord.bar_time);
   int age_min = (int)((TimeCurrent() - bar_dt) / 60);
   if(bar_dt == 0 || age_min > InpMaxDecisionAgeMin)
   {
      Print("[TradeExecutor:Gerchik] Наказ застарів (bar_time=", ord.bar_time, ", вік=", age_min,
            " хв > ", InpMaxDecisionAgeMin, " хв) — пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   // 2. Захист від дублювання позицій
   if(!InpAllowMultiplePositions && HasOpenPosition())
   {
      Print("[TradeExecutor:Gerchik] Вже є відкрита позиція (Magic=", InpMagic, ") — пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   // 3. Захист від розширення спреду
   long spread_points = SymbolInfoInteger(g_symbol, SYMBOL_SPREAD);
   if(spread_points > InpMaxSpreadPoints)
   {
      Print("[TradeExecutor:Gerchik] Спред завеликий (", spread_points, " > ", InpMaxSpreadPoints, ") — пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   // 4. Валідність цін з наказу
   if(ord.stop_loss <= 0 || ord.take_profit <= 0 || ord.entry_price <= 0)
   {
      Print("[TradeExecutor:Gerchik] Некоректні ціни в наказі (entry=", ord.entry_price,
            " SL=", ord.stop_loss, " TP=", ord.take_profit, ") — пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   int digits = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
   double point = SymbolInfoDouble(g_symbol, SYMBOL_POINT);

   double ask = SymbolInfoDouble(g_symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(g_symbol, SYMBOL_BID);
   double market_price = (ord.direction == 1) ? ask : bid;

   // 5. Захист від зсуву ціни (slippage guard): якщо ринок уже далеко
   // від запланованого entry_price — RR, який порахував Python, більше
   // не дійсний, краще пропустити угоду, ніж відкрити її "наосліп".
   double drift_points = MathAbs(market_price - ord.entry_price) / point;
   if(drift_points > InpMaxEntryDriftPoints)
   {
      Print("[TradeExecutor:Gerchik] Ціна відійшла задалеко від наказу (drift=",
            DoubleToString(drift_points, 1), " pts > ", InpMaxEntryDriftPoints,
            " pts, planned=", DoubleToString(ord.entry_price, digits),
            " market=", DoubleToString(market_price, digits), ") — пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   // 6. SL/TP — ГОТОВІ АБСОЛЮТНІ ЦІНИ з наказу, EA їх НЕ перераховує
   // (на відміну від старої версії, де SL/TP рахувались тут із
   // atr_value*sl_atr_mult/tp_atr_mult відносно поточної ринкової ціни).
   double sl = NormalizeDouble(ord.stop_loss, digits);
   double tp = NormalizeDouble(ord.take_profit, digits);
   double sl_distance = MathAbs(market_price - sl);

   double lot = CalcLotSize(sl_distance);
   if(lot <= 0)
   {
      Print("[TradeExecutor:Gerchik] Розрахований лот = 0 — угоду скасовано.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   string comment = StringFormat("%s P=%.2f tau=%.2f RR=%.1f", ord.signal_type, ord.ml_probability, ord.tau, ord.rr);
   bool success = false;

   if(ord.direction == 1)
   {
      Print("[TradeExecutor:Gerchik] СИГНАЛ LONG (", ord.signal_type, "): ", g_symbol, " lot=", lot,
            " Ask=", ask, " SL=", sl, " TP=", tp, " P(win)=", ord.ml_probability, " RR=", ord.rr);

      if(InpDryRun)
      {
         Print("[TradeExecutor:Gerchik] DRY RUN — BUY ордер НЕ відправлено");
         success = true;
      }
      else
      {
         success = trade.Buy(lot, g_symbol, ask, sl, tp, comment);
      }
   }
   else if(ord.direction == -1)
   {
      Print("[TradeExecutor:Gerchik] СИГНАЛ SHORT (", ord.signal_type, "): ", g_symbol, " lot=", lot,
            " Bid=", bid, " SL=", sl, " TP=", tp, " P(win)=", ord.ml_probability, " RR=", ord.rr);

      if(InpDryRun)
      {
         Print("[TradeExecutor:Gerchik] DRY RUN — SELL ордер НЕ відправлено");
         success = true;
      }
      else
      {
         success = trade.Sell(lot, g_symbol, bid, sl, tp, comment);
      }
   }
   else
   {
      Print("[TradeExecutor:Gerchik] direction=0 у наказі — це не мало б статись (Python шле лише 1/-1). Пропуск.");
      g_last_processed_bar_time = ord.bar_time;
      return;
   }

   if(!InpDryRun)
   {
      if(!success)
         Print("[TradeExecutor:Gerchik] Помилка відправки ордера: ", trade.ResultRetcodeDescription());
      else
         Print("[TradeExecutor:Gerchik] Ордер відправлено успішно, ticket=", trade.ResultOrder());
   }

   g_last_processed_bar_time = ord.bar_time;
}

// Керування вже відкритою позицією: time-stop / беззбиток / трейлінг.
// Логіка сама по собі не залежить від формату наказу — незмінна відносно
// оригіналу, окрім default-значень (Breakeven вимкнено за замовчуванням,
// див. коментар угорі файлу) і буфера беззбитку (0 замість 20 — точний
// беззбиток, як у decision/trade_manager.py:BreakevenPolicy).
void ManageOpenPosition()
{
   ulong ticket = FindOpenPositionTicket();
   if(ticket == 0)
      return;

   if(!PositionSelectByTicket(ticket))
      return;

   long   pos_type   = PositionGetInteger(POSITION_TYPE);
   double entry_price= PositionGetDouble(POSITION_PRICE_OPEN);
   double cur_sl      = PositionGetDouble(POSITION_SL);
   double cur_tp      = PositionGetDouble(POSITION_TP);
   datetime open_time = (datetime)PositionGetInteger(POSITION_TIME);

   double point = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
   int    digits = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);

   //── 1. Time-stop ─────────────────────────────────────────────────
   if(InpTimeStopMinutes > 0)
   {
      int age_min = (int)((TimeCurrent() - open_time) / 60);
      if(age_min >= InpTimeStopMinutes)
      {
         CloseTicket(ticket, StringFormat("Time-stop (%d хв >= %d хв)", age_min, InpTimeStopMinutes));
         return;
      }
   }

   //── 2. Беззбитковість (вимкнено за замовчуванням) ─────────────────
   if(InpUseBreakeven)
   {
      double cur_price = (pos_type == POSITION_TYPE_BUY)
                          ? SymbolInfoDouble(g_symbol, SYMBOL_BID)
                          : SymbolInfoDouble(g_symbol, SYMBOL_ASK);

      double profit_points = (pos_type == POSITION_TYPE_BUY)
                              ? (cur_price - entry_price) / point
                              : (entry_price - cur_price) / point;

      if(profit_points >= InpBreakevenTriggerPoints)
      {
         double be_sl = (pos_type == POSITION_TYPE_BUY)
                        ? NormalizeDouble(entry_price + InpBreakevenBufferPoints * point, digits)
                        : NormalizeDouble(entry_price - InpBreakevenBufferPoints * point, digits);

         bool improves = (pos_type == POSITION_TYPE_BUY) ? (be_sl > cur_sl) : (cur_sl == 0 || be_sl < cur_sl);
         if(improves)
         {
            if(!InpDryRun)
            {
               if(trade.PositionModify(ticket, be_sl, cur_tp))
               {
                  Print("[TradeExecutor:Gerchik] Беззбиток встановлено: SL=", DoubleToString(be_sl, digits));
                  cur_sl = be_sl;
               }
               else
                  Print("[TradeExecutor:Gerchik] Помилка встановлення беззбитку: ", trade.ResultRetcodeDescription());
            }
            else
            {
               Print("[TradeExecutor:Gerchik] DRY RUN — беззбиток був би встановлений: SL=", DoubleToString(be_sl, digits));
            }
         }
      }
   }

   //── 3. Трейлінг-стоп (вимкнено за замовчуванням) ──────────────────
   if(InpUseTrailingStop)
   {
      double cur_price = (pos_type == POSITION_TYPE_BUY)
                          ? SymbolInfoDouble(g_symbol, SYMBOL_BID)
                          : SymbolInfoDouble(g_symbol, SYMBOL_ASK);

      double profit_points = (pos_type == POSITION_TYPE_BUY)
                              ? (cur_price - entry_price) / point
                              : (entry_price - cur_price) / point;

      if(profit_points >= InpTrailingStartPoints)
      {
         double new_sl = (pos_type == POSITION_TYPE_BUY)
                          ? NormalizeDouble(cur_price - InpTrailingStepPoints * point, digits)
                          : NormalizeDouble(cur_price + InpTrailingStepPoints * point, digits);

         bool improves = (pos_type == POSITION_TYPE_BUY) ? (new_sl > cur_sl) : (cur_sl == 0 || new_sl < cur_sl);

         if(improves)
         {
            if(!InpDryRun)
            {
               if(trade.PositionModify(ticket, new_sl, cur_tp))
                  Print("[TradeExecutor:Gerchik] Трейлінг SL оновлено: ", DoubleToString(new_sl, digits));
               else
                  Print("[TradeExecutor:Gerchik] Помилка трейлінгу: ", trade.ResultRetcodeDescription());
            }
            else
            {
               Print("[TradeExecutor:Gerchik] DRY RUN — трейлінг SL був би: ", DoubleToString(new_sl, digits));
            }
         }
      }
   }
}
//+------------------------------------------------------------------+