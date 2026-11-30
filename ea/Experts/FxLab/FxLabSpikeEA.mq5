//+------------------------------------------------------------------+
//| FxLabSpikeEA.mq5                                                  |
//| Minimal template EA for the M4 parity spike (gate G-4).           |
//| Trend family: EMA cross + ADX filter, SL/TP as ATR multiples.     |
//| Must stay identical to fxlab.rules.trend and fxlab.backtest       |
//| (engine timing, sizing and the RK limits it simulates).           |
//|                                                                   |
//| SAFETY: runs ONLY inside the Strategy Tester. OnInit refuses any  |
//| live or demo chart, so this EA can never send a real order.       |
//|                                                                   |
//| Output (Common\Files\fxapp\parity):                               |
//|   ea_trades_<SYMBOL>_<TAG>.csv   one row per closed position      |
//|   ea_skipped_<SYMBOL>_<TAG>.csv  signals not taken, with reason   |
//|   ea_quotes_<SYMBOL>_<TAG>.csv   per H1 bar, tradable ticks only: |
//|                                  first Bid and spread, Bid and Ask |
//|                                  extremes (the Python parity run  |
//|                                  replays these prices)            |
//+------------------------------------------------------------------+
#property copyright   "FX Lab"
#property version     "1.00"
#property description "FX Lab M4 parity spike. Strategy Tester only."

#include <Trade\Trade.mqh>

//--- strategy (fxlab.rules.trend.TrendParams)
input int    InpFast           = 21;    // EMA fast period
input int    InpSlow           = 89;    // EMA slow period
input int    InpAdxPeriod      = 14;    // ADX period
input double InpAdxMin         = 20.0;  // Minimum ADX on the cross bar
input int    InpAtrPeriod      = 14;    // ATR period
input double InpSlAtr          = 1.5;   // SL distance in ATR
input double InpTpAtr          = 3.0;   // TP distance in ATR
//--- hard limits (fxlab.backtest.engine.BacktestConfig)
input double InpRiskFraction   = 0.025; // RK-01 risk per trade incl. commission
input double InpDailyLossLimit = 0.05;  // RK-02 of the server day's opening equity
input double InpMaxDrawdown    = 0.30;  // RK-03 from peak equity: close and halt
input double InpMaxLot         = 0.01;  // RK-05 (0 = broker maximum)
input int    InpFridayBlockHrs = 2;     // RK-09 no entries in Friday's last N server hours
input double InpCommissionSide = 3.5;   // Commission per lot per side, for sizing
input long   InpMagic          = 4100101; // RK-11 magic number
input string InpRunTag         = "parity"; // Output file tag

CTrade   g_trade;
int      g_fast = INVALID_HANDLE, g_slow = INVALID_HANDLE;
int      g_adx = INVALID_HANDLE, g_atr = INVALID_HANDLE;
datetime g_last_bar = 0;
double   g_peak = 0.0, g_day_start = 0.0;
int      g_day = -1;
bool     g_daily_blocked = false, g_halted = false;
//--- orders queued at the bar's open, retried on later ticks while the session is closed
bool     g_pending_exit = false;
int      g_pending_dir = 0;
datetime g_pending_signal = 0;
double   g_pending_sl = 0.0, g_pending_tp = 0.0;
//--- per-bar prices of the ticks the tester could trade on (stops ignore closed sessions)
datetime g_q_time[];
double   g_q_bid_open[], g_q_spread[], g_q_bid_high[], g_q_bid_low[], g_q_ask_high[], g_q_ask_low[];
string   g_skipped[];

//+------------------------------------------------------------------+
int OnInit()
  {
   if(!MQLInfoInteger(MQL_TESTER))
     {
      Print("FxLabSpikeEA runs only in the Strategy Tester; refusing to start.");
      return(INIT_FAILED);
     }
   if(_Period != PERIOD_H1 || InpFast < 1 || InpFast >= InpSlow || InpSlAtr <= 0 || InpTpAtr <= 0)
      return(INIT_PARAMETERS_INCORRECT);
   g_fast = iMA(_Symbol, PERIOD_H1, InpFast, 0, MODE_EMA, PRICE_CLOSE);
   g_slow = iMA(_Symbol, PERIOD_H1, InpSlow, 0, MODE_EMA, PRICE_CLOSE);
   g_adx  = iADX(_Symbol, PERIOD_H1, InpAdxPeriod);
   g_atr  = iATR(_Symbol, PERIOD_H1, InpAtrPeriod);
   if(g_fast == INVALID_HANDLE || g_slow == INVALID_HANDLE || g_adx == INVALID_HANDLE
      || g_atr == INVALID_HANDLE)
      return(INIT_FAILED);
   g_trade.SetExpertMagicNumber(InpMagic);
   g_peak = g_day_start = AccountInfoDouble(ACCOUNT_EQUITY);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   WriteTrades();
   WriteSkipped();
   WriteQuotes();
   IndicatorRelease(g_fast);
   IndicatorRelease(g_slow);
   IndicatorRelease(g_adx);
   IndicatorRelease(g_atr);
  }

//+------------------------------------------------------------------+
//| Value of shift `shift` in buffer `buffer`; false if not ready.   |
//+------------------------------------------------------------------+
bool Value(const int handle, const int buffer, const int shift, double &out)
  {
   double v[];
   if(CopyBuffer(handle, buffer, shift, 1, v) != 1 || v[0] == EMPTY_VALUE)
      return(false);
   out = v[0];
   return(true);
  }

//--- Cross on the closed bar (shift 1): +1 up, -1 down, 0 none.
int Cross()
  {
   double f1, s1, f2, s2;
   if(!Value(g_fast, 0, 1, f1) || !Value(g_slow, 0, 1, s1)
      || !Value(g_fast, 0, 2, f2) || !Value(g_slow, 0, 2, s2))
      return(0);
   bool above_now = f1 > s1, above_before = f2 > s2;
   if(above_now && !above_before)
      return(1);
   if(!above_now && above_before)
      return(-1);
   return(0);
  }

//--- Account-currency value of a 1.0 price move on 1 lot (fxlab.backtest.costs).
double ValuePerPriceUnit(const double price)
  {
   string account = AccountInfoString(ACCOUNT_CURRENCY);
   double contract = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE);
   if(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT) == account)
      return(contract);
   if(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE) == account)
      return(contract / price);
   return(-1.0);
  }

//--- Lots for the trade (fxlab.backtest.sizing.position_size); 0 with a reason if rejected.
double SizeLots(const double equity, const double sl_distance, const double price, string &reason)
  {
   if(sl_distance <= 0.0)
     { reason = "invalid_sl"; return(0.0); }
   if(equity <= 0.0)
     { reason = "no_equity"; return(0.0); }
   double value = ValuePerPriceUnit(price);
   if(value <= 0.0)
     { reason = "no_conversion"; return(0.0); }
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double move = sl_distance * value;
   double budget = equity * InpRiskFraction;
   double steps = MathFloor(budget / (move + 2.0 * InpCommissionSide) / step + 1e-9);
   double cap = InpMaxLot > 0.0 ? MathMin(vmax, InpMaxLot) : vmax;
   steps = MathMin(steps, MathFloor(cap / step + 1e-9));
   //--- the broker rounds commission up per side; step down if that breaks the budget
   while(steps > 0 && steps * step * move + 2.0 * CommissionMoney(steps * step) > budget + 1e-9)
      steps--;
   double lots = NormalizeDouble(steps * step, 8);
   if(lots < vmin - 1e-9)
     { reason = "risk_too_high"; return(0.0); }
   return(lots);
  }

//--- One side's commission, rounded up to the cent (fxlab.backtest.costs.commission_money).
double CommissionMoney(const double lots)
  {
   return(MathCeil(NormalizeDouble(lots * InpCommissionSide * 100.0, 6)) / 100.0);
  }

bool HasPosition()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
      if(PositionGetSymbol(i) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return(true);
   return(false);
  }

//--- Closes this EA's position; false while it is still open (e.g. session closed).
bool ClosePosition(const string why)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
      if(PositionGetSymbol(i) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
        {
         if(!g_trade.PositionClose(PositionGetInteger(POSITION_TICKET)))
           {
            PrintFormat("FxLab: close (%s) failed: %d", why, g_trade.ResultRetcode());
            return(false);
           }
        }
   return(true);
  }

//--- True when `t` falls in one of the symbol's trading sessions for that weekday.
bool InTradeSession(const datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t, d);
   long second = (long)t % 86400;
   datetime from, to;
   for(uint i = 0; SymbolInfoSessionTrade(_Symbol, (ENUM_DAY_OF_WEEK)d.day_of_week, i, from, to); i++)
      if(second >= (long)from && second < (long)to)
         return(true);
   return(false);
  }

void Skip(const datetime signal_time, const int direction, const string reason)
  {
   int n = ArraySize(g_skipped);
   ArrayResize(g_skipped, n + 1, 1024);
   g_skipped[n] = IntegerToString((long)signal_time) + "," + IntegerToString(direction) + "," + reason;
  }

//+------------------------------------------------------------------+
//| One pass per new H1 bar: the events of the bar that just closed, |
//| then the fills at this bar's open (fxlab.backtest.engine.run).   |
//+------------------------------------------------------------------+
void OnTick()
  {
   datetime bar_time = iTime(_Symbol, PERIOD_H1, 0);
   if(bar_time == 0)
      return;
   TrackQuote(bar_time);
   if(bar_time != g_last_bar)
      NewBar(bar_time);
   //--- orders go out on the first tick the session accepts, the one TrackQuote records
   if(!InTradeSession(TimeCurrent()))
      return;
   if(g_pending_exit && ClosePosition("exit_signal"))
      g_pending_exit = false;
   if(!g_pending_exit && g_pending_dir != 0)
      TryEntry();
  }

void NewBar(const datetime bar_time)
  {
   if(g_pending_dir != 0)
     {
      Skip(g_pending_signal, g_pending_dir, "market_closed");
      g_pending_dir = 0;
     }
   bool first = g_last_bar == 0;
   g_last_bar = bar_time;
   datetime signal_time = iTime(_Symbol, PERIOD_H1, 1);

   //--- at the close of the previous bar: RK-03, RK-02, then the signal
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   g_peak = MathMax(g_peak, equity);
   if(!g_halted && equity <= g_peak * (1.0 - InpMaxDrawdown))
     {
      g_pending_exit = !ClosePosition("halt");
      g_halted = true;
     }
   if(g_day_start - equity >= g_day_start * InpDailyLossLimit)
      g_daily_blocked = true;

   int cross = first ? 0 : Cross();
   int direction = 0;
   double sl_distance = 0.0, tp_distance = 0.0;
   if(cross != 0)
     {
      double strength, volatility;
      if(Value(g_adx, MAIN_LINE, 1, strength) && Value(g_atr, 0, 1, volatility)
         && strength >= InpAdxMin)
        {
         direction = cross;
         sl_distance = InpSlAtr * volatility;
         tp_distance = InpTpAtr * volatility;
        }
     }
   bool exiting = cross != 0 && HasPosition();
   bool queued = false;
   if(direction != 0)
     {
      if(g_halted)
         Skip(signal_time, direction, "halted");
      else if(g_daily_blocked)
         Skip(signal_time, direction, "daily_loss");
      else if(HasPosition() && !exiting)
         Skip(signal_time, direction, "position_open");
      else
         queued = true;
     }

   //--- new server day: RK-02 restarts from this equity
   MqlDateTime now;
   TimeToStruct(bar_time, now);
   if(now.day_of_year != g_day)
     {
      g_day = now.day_of_year;
      g_day_start = AccountInfoDouble(ACCOUNT_EQUITY);
      g_daily_blocked = false;
     }

   //--- at this bar's open: exit, then entry (OnTick sends both and retries them)
   if(exiting)
      g_pending_exit = true;
   if(!queued)
      return;
   if(now.day_of_week == 5 && now.hour >= 24 - InpFridayBlockHrs)
     { Skip(signal_time, direction, "weekend_block"); return; }
   g_pending_dir = direction;
   g_pending_signal = signal_time;
   g_pending_sl = sl_distance;
   g_pending_tp = tp_distance;
  }

//--- Records the prices of ticks inside a trading session (the only ones stops act on).
void TrackQuote(const datetime bar_time)
  {
   if(!InTradeSession(TimeCurrent()))
      return;
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   int n = ArraySize(g_q_time);
   if(n > 0 && g_q_time[n - 1] == bar_time)
     {
      g_q_bid_high[n - 1] = MathMax(g_q_bid_high[n - 1], bid);
      g_q_bid_low[n - 1] = MathMin(g_q_bid_low[n - 1], bid);
      g_q_ask_high[n - 1] = MathMax(g_q_ask_high[n - 1], ask);
      g_q_ask_low[n - 1] = MathMin(g_q_ask_low[n - 1], ask);
      return;
     }
   ArrayResize(g_q_time, n + 1, 4096);
   ArrayResize(g_q_bid_open, n + 1, 4096);
   ArrayResize(g_q_spread, n + 1, 4096);
   ArrayResize(g_q_bid_high, n + 1, 4096);
   ArrayResize(g_q_bid_low, n + 1, 4096);
   ArrayResize(g_q_ask_high, n + 1, 4096);
   ArrayResize(g_q_ask_low, n + 1, 4096);
   g_q_time[n] = bar_time;
   g_q_bid_open[n] = bid;
   g_q_spread[n] = MathRound((ask - bid) / _Point);
   g_q_bid_high[n] = bid;
   g_q_bid_low[n] = bid;
   g_q_ask_high[n] = ask;
   g_q_ask_low[n] = ask;
  }

//--- Sends the queued entry. The first bar of the week can open before the session does
//--- (retcode 10018): the entry stays queued and is retried until this bar ends.
void TryEntry()
  {
   if(HasPosition())
     {
      Skip(g_pending_signal, g_pending_dir, "position_open");
      g_pending_dir = 0;
      return;
     }
   int direction = g_pending_dir;
   double price = direction > 0 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK)
                                : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   string reason = "";
   double lots = SizeLots(AccountInfoDouble(ACCOUNT_BALANCE), g_pending_sl, price, reason);
   if(lots <= 0.0)
     {
      Skip(g_pending_signal, direction, reason);
      g_pending_dir = 0;
      return;
     }
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double sl = NormalizeDouble(price - direction * g_pending_sl, digits);
   double tp = NormalizeDouble(price + direction * g_pending_tp, digits);
   bool sent = direction > 0 ? g_trade.Buy(lots, _Symbol, price, sl, tp, "fxlab")
                             : g_trade.Sell(lots, _Symbol, price, sl, tp, "fxlab");
   if(!sent && g_trade.ResultRetcode() == TRADE_RETCODE_MARKET_CLOSED)
      return;
   if(!sent)
      Skip(g_pending_signal, direction, "order_failed_" + IntegerToString(g_trade.ResultRetcode()));
   g_pending_dir = 0;
  }

//+------------------------------------------------------------------+
string ReasonName(const long reason, const string comment)
  {
   if(reason == DEAL_REASON_SL)
      return("sl");
   if(reason == DEAL_REASON_TP)
      return("tp");
   if(reason == DEAL_REASON_SO)
      return("stop_out");
   if(StringFind(comment, "end of test") >= 0)
      return("end");
   return("expert");
  }

int OpenCommon(const string kind)
  {
   FolderCreate("fxapp", FILE_COMMON);
   FolderCreate("fxapp\\parity", FILE_COMMON);
   string name = "fxapp\\parity\\ea_" + kind + "_" + _Symbol + "_" + InpRunTag + ".csv";
   int file = FileOpen(name, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(file == INVALID_HANDLE)
      PrintFormat("FxLab: cannot open %s (error %d)", name, GetLastError());
   return(file);
  }

//--- One row per closed position, times in server seconds (Python converts to UTC).
void WriteTrades()
  {
   int file = OpenCommon("trades");
   if(file == INVALID_HANDLE)
      return;
   FileWriteString(file, "position_id,direction,lots,entry_time,entry_price,exit_time,exit_price,"
                   "exit_reason,profit,commission,swap\n");
   HistorySelect(0, TimeCurrent() + 86400);
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong out_deal = HistoryDealGetTicket(i);
      if(HistoryDealGetInteger(out_deal, DEAL_ENTRY) != DEAL_ENTRY_OUT
         || HistoryDealGetInteger(out_deal, DEAL_MAGIC) != InpMagic)
         continue;
      long position = HistoryDealGetInteger(out_deal, DEAL_POSITION_ID);
      ulong in_deal = 0;
      for(int j = 0; j < i; j++)
        {
         ulong t = HistoryDealGetTicket(j);
         if(HistoryDealGetInteger(t, DEAL_POSITION_ID) == position
            && HistoryDealGetInteger(t, DEAL_ENTRY) == DEAL_ENTRY_IN)
           { in_deal = t; break; }
        }
      if(in_deal == 0)
         continue;
      int direction = HistoryDealGetInteger(in_deal, DEAL_TYPE) == DEAL_TYPE_BUY ? 1 : -1;
      double commission = HistoryDealGetDouble(in_deal, DEAL_COMMISSION)
                          + HistoryDealGetDouble(out_deal, DEAL_COMMISSION);
      string line = IntegerToString(position) + "," + IntegerToString(direction) + ","
                    + DoubleToString(HistoryDealGetDouble(in_deal, DEAL_VOLUME), 2) + ","
                    + IntegerToString(HistoryDealGetInteger(in_deal, DEAL_TIME)) + ","
                    + DoubleToString(HistoryDealGetDouble(in_deal, DEAL_PRICE), 8) + ","
                    + IntegerToString(HistoryDealGetInteger(out_deal, DEAL_TIME)) + ","
                    + DoubleToString(HistoryDealGetDouble(out_deal, DEAL_PRICE), 8) + ","
                    + ReasonName(HistoryDealGetInteger(out_deal, DEAL_REASON),
                                 HistoryDealGetString(out_deal, DEAL_COMMENT)) + ","
                    + DoubleToString(HistoryDealGetDouble(out_deal, DEAL_PROFIT), 2) + ","
                    + DoubleToString(commission, 2) + ","
                    + DoubleToString(HistoryDealGetDouble(out_deal, DEAL_SWAP), 2);
      FileWriteString(file, line + "\n");
     }
   FileClose(file);
  }

void WriteSkipped()
  {
   int file = OpenCommon("skipped");
   if(file == INVALID_HANDLE)
      return;
   FileWriteString(file, "signal_time,direction,reason\n");
   for(int i = 0; i < ArraySize(g_skipped); i++)
      FileWriteString(file, g_skipped[i] + "\n");
   FileClose(file);
  }

void WriteQuotes()
  {
   int file = OpenCommon("quotes");
   if(file == INVALID_HANDLE)
      return;
   FileWriteString(file, "time,bid_open,spread_open,bid_high,bid_low,ask_high,ask_low\n");
   for(int i = 0; i < ArraySize(g_q_time); i++)
      FileWriteString(file, IntegerToString((long)g_q_time[i]) + ","
                      + DoubleToString(g_q_bid_open[i], 8) + ","
                      + DoubleToString(g_q_spread[i], 0) + ","
                      + DoubleToString(g_q_bid_high[i], 8) + ","
                      + DoubleToString(g_q_bid_low[i], 8) + ","
                      + DoubleToString(g_q_ask_high[i], 8) + ","
                      + DoubleToString(g_q_ask_low[i], 8) + "\n");
   FileClose(file);
  }
//+------------------------------------------------------------------+
