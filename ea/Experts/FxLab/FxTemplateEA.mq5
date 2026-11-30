//+------------------------------------------------------------------+
//| FxTemplateEA.mq5                                                  |
//| FX Lab template EA (section 6): runs one exported strategy        |
//| configuration under hard risk limits.                             |
//|                                                                   |
//|   ConfigLoader  .cfg checks: checksum, schema, expiry, mode and   |
//|                 account (RK-12); any doubt = Halted               |
//|   SignalEngine  trend family rules on closed H1 bars              |
//|   RiskGuard     RK-01..RK-13, vetoes every order                  |
//|   Execution     CTrade with bounded retries                       |
//|   StateStore    peak equity, day, halt: survive a restart         |
//|   Journal       CSV of every event for the app (FR-53)            |
//|                                                                   |
//| Files: MT5 Common\Files\fxapp\ (fxapp\tester\ in the tester):     |
//|   strategies\<InpConfig>, journal\<stem>.csv, state\<stem>.state, |
//|   blackout.txt (RK-10), kill_switch (RK-13).                      |
//| The EA never enables Algo Trading or changes terminal settings.   |
//+------------------------------------------------------------------+
#property copyright   "FX Lab"
#property version     "1.00"
#property description "FX Lab template EA: one strategy configuration under hard risk limits."

#include <FxLab\ConfigLoader.mqh>
#include <FxLab\SignalEngine.mqh>
#include <FxLab\StateStore.mqh>
#include <FxLab\RiskGuard.mqh>
#include <FxLab\Execution.mqh>

input string InpConfig              = "";    // Strategy file in fxapp\strategies
input group "Hard risk limits (section 6.2)"
input double InpRiskFraction        = 0.025; // RK-01 risk per trade (of equity, incl. commission)
input double InpDailyLossLimit      = 0.05;  // RK-02 daily loss (of the server day's opening equity)
input double InpMaxDrawdown         = 0.30;  // RK-03 drawdown from peak equity: close and halt
input double InpDrawdownWarning     = 0.20;  // RK-03a early drawdown warning
input int    InpMaxPositionsEa      = 1;     // RK-04 open positions of this EA
input int    InpMaxPositionsAccount = 1;     // RK-04 open positions on the whole account
input double InpMaxLot              = 0.01;  // RK-05 maximum lot per order
input int    InpMaxSpreadPoints     = 20;    // RK-06 maximum spread at entry (points)
input int    InpDeviationPoints     = 10;    // RK-07 maximum slippage (points)
input int    InpMinSlPoints         = 0;     // RK-08 minimum SL beyond the broker stop level (points)
input int    InpFridayBlockHrs      = 2;     // RK-09 no entries in Friday's last N server hours
input double InpCommissionSide      = 3.5;   // Commission per lot per side, for sizing
input group "Operator"
input bool   InpClearHalt           = false; // Clear a saved RK-03 halt at start (a person's decision)

CJournal       g_journal;
CSignalEngine  g_signals;
CRiskGuard     g_guard;
CExecution     g_exec;
CStateStore    g_store;
StrategyConfig g_cfg;
RiskState      g_state;
bool           g_config_halted = false;
string         g_blackout_error = "";
//--- entry queued at the bar's open, retried while the session is closed
bool           g_pending_exit = false;
int            g_pending_dir = 0;
datetime       g_pending_signal = 0;
double         g_pending_sl = 0.0, g_pending_tp = 0.0;

//+------------------------------------------------------------------+
string ConfigStem()
  {
   string stem = InpConfig;
   if(StringLen(stem) > 4 && StringSubstr(stem, StringLen(stem) - 4) == ".cfg")
      stem = StringSubstr(stem, 0, StringLen(stem) - 4);
   return(stem == "" ? "no_config" : stem);
  }

int ServerDay(const datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t, d);
   return(d.year * 10000 + d.mon * 100 + d.day);
  }

void Halt(const string reason, const string detail)
  {
   g_state.halted = true;
   g_state.halt_reason = reason;
   g_pending_dir = 0;
   g_journal.Event("halted", reason, detail);
   g_store.Save(g_state);
   Comment("FX Lab: HALTED (" + reason + ")");
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   if(_Period != PERIOD_H1)
     {
      Print("FxTemplateEA runs on H1 charts only.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   RiskLimits limits;
   limits.risk_fraction = InpRiskFraction;
   limits.daily_loss = InpDailyLossLimit;
   limits.max_drawdown = InpMaxDrawdown;
   limits.drawdown_warning = InpDrawdownWarning;
   limits.max_positions_ea = InpMaxPositionsEa;
   limits.max_positions_account = InpMaxPositionsAccount;
   limits.max_lot = InpMaxLot;
   limits.max_spread_points = InpMaxSpreadPoints;
   limits.deviation_points = InpDeviationPoints;
   limits.min_sl_points = InpMinSlPoints;
   limits.friday_block_hours = InpFridayBlockHrs;
   limits.commission_side = InpCommissionSide;
   string invalid = g_guard.Validate(limits);
   if(invalid != "")
     {
      Print("FxTemplateEA inputs: ", invalid);
      return(INIT_PARAMETERS_INCORRECT);
     }
   string stem = ConfigStem();
   g_journal.Open(stem);
   g_journal.Event("init", "", "ea_version=" + FXLAB_EA_VERSION + " config=" + InpConfig
                   + " tester=" + IntegerToString(MQLInfoInteger(MQL_TESTER)));

   string reason = LoadConfig(InpConfig, g_cfg);
   if(reason == "")
      reason = CheckDeployment(g_cfg);
   if(reason == "" && !g_signals.Init(g_cfg))
      reason = "indicators";
   if(reason != "")
     {
      g_config_halted = true;
      g_journal.Event("halted", reason, "configuration refused; no trading");
      Comment("FX Lab: HALTED (" + reason + ")");
      return(INIT_SUCCEEDED);  // stays on the chart, visibly halted
     }
   g_journal.Event("config_ok", "", "strategy=" + g_cfg.strategy_id + " version="
                   + g_cfg.strategy_version + " magic=" + IntegerToString(g_cfg.magic) + " mode="
                   + g_cfg.mode + " hash=" + g_cfg.config_hash);
   g_guard.Init(limits, g_cfg.magic);
   g_exec.Init(g_cfg.magic, InpDeviationPoints, GetPointer(g_journal));

   g_store.Init(stem);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   g_state.peak_equity = equity;
   g_state.day = ServerDay(TimeCurrent());
   g_state.day_start_equity = equity;
   g_state.daily_blocked = false;
   g_state.halted = false;
   g_state.halt_reason = "";
   g_state.dd_warned = false;
   g_state.last_bar = 0;
   if(g_store.Load(g_state))
      g_journal.Event("state_restored", "", "halted=" + (g_state.halted ? "1" : "0")
                      + " peak=" + DoubleToString(g_state.peak_equity, 2)
                      + " day=" + IntegerToString(g_state.day));
   if(g_state.halted && InpClearHalt)
     {
      g_journal.Event("halt_cleared", g_state.halt_reason, "cleared by the operator input");
      g_state.halted = false;
      g_state.halt_reason = "";
      g_state.dd_warned = false;
      g_state.peak_equity = equity;
     }
   if(g_state.halted)
     {
      g_journal.Event("halted", g_state.halt_reason, "restored halt; a person must clear it");
      Comment("FX Lab: HALTED (" + g_state.halt_reason + ")");
     }
   g_store.Save(g_state);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   if(!g_config_halted)
      g_store.Save(g_state);
   g_journal.Event("deinit", IntegerToString(reason));
   g_journal.Close();
   g_signals.Release();
   Comment("");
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

//--- RK-02, RK-03a, RK-03 on the live equity.
void UpdateRisk(const datetime now)
  {
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   int day = ServerDay(now);
   if(day != g_state.day)
     {
      g_state.day = day;
      g_state.day_start_equity = equity;
      g_state.daily_blocked = false;
      g_store.Save(g_state);
     }
   if(g_state.halted)
      return;
   if(equity > g_state.peak_equity)
     {
      g_state.peak_equity = equity;
      g_state.dd_warned = false;
     }
   double drawdown = g_state.peak_equity > 0.0 ? 1.0 - equity / g_state.peak_equity : 0.0;
   string detail = "equity=" + DoubleToString(equity, 2) + " peak="
                   + DoubleToString(g_state.peak_equity, 2) + " dd="
                   + DoubleToString(drawdown * 100.0, 2) + "%";
   if(drawdown >= InpMaxDrawdown)
     {
      Halt("max_drawdown", detail);
      g_exec.CloseAll("halt");  // OnTick retries while the session is closed
      return;
     }
   if(!g_state.dd_warned && drawdown >= InpDrawdownWarning)
     {
      g_state.dd_warned = true;
      g_journal.Event("dd_warning", "", detail);
      g_store.Save(g_state);
     }
   if(!g_state.daily_blocked
      && g_state.day_start_equity - equity >= g_state.day_start_equity * InpDailyLossLimit)
     {
      g_state.daily_blocked = true;
      g_journal.Event("daily_block", "", "day_start=" + DoubleToString(g_state.day_start_equity, 2)
                      + " equity=" + DoubleToString(equity, 2));
      g_store.Save(g_state);
     }
  }

//+------------------------------------------------------------------+
//| Per tick: risk first, then the new bar, then the queued orders.   |
//+------------------------------------------------------------------+
void OnTick()
  {
   if(g_config_halted)
      return;
   datetime now = TimeCurrent();
   UpdateRisk(now);
   bool session = InTradeSession(now);
   if(g_state.halted)
     {
      if(session && g_guard.OwnPositions() > 0)
         g_exec.CloseAll("halt");
      return;
     }
   datetime bar_time = iTime(_Symbol, PERIOD_H1, 0);
   if(bar_time == 0)
      return;
   if(bar_time != g_state.last_bar)
      NewBar(bar_time);
   if(!session)
      return;
   if(g_pending_exit && g_exec.CloseAll("exit_signal"))
      g_pending_exit = false;
   if(!g_pending_exit && g_pending_dir != 0)
      TryEntry();
  }

void NewBar(const datetime bar_time)
  {
   if(g_pending_dir != 0)
     {
      g_journal.Write("rejected", g_pending_dir, 0, 0.0, 0.0, 0.0, 0.0, "market_closed",
                      "signal=" + IntegerToString((long)g_pending_signal));
      g_pending_dir = 0;
     }
   bool first = g_state.last_bar == 0;
   g_state.last_bar = bar_time;
   string blackout = g_guard.LoadBlackout();
   if(blackout != "" && blackout != g_blackout_error)
      g_journal.Event("error", "blackout_invalid", blackout);
   g_blackout_error = blackout;
   g_store.Save(g_state);
   if(first)
      return;  // never act on a signal older than this EA's start

   Signal signal;
   g_signals.Evaluate(signal);
   if(signal.cross != 0 && g_guard.OwnPositions() > 0)
     {
      g_pending_exit = true;
      g_journal.Write("exit_signal", signal.cross, 0, 0.0, 0.0, 0.0, 0.0, "", "");
     }
   if(signal.direction == 0)
      return;
   g_journal.Write("signal", signal.direction, 0, iClose(_Symbol, PERIOD_H1, 1), 0.0,
                   signal.sl_distance, signal.tp_distance, "",
                   "bar=" + IntegerToString((long)signal.bar_time));
   g_pending_dir = signal.direction;
   g_pending_signal = signal.bar_time;
   g_pending_sl = signal.sl_distance;
   g_pending_tp = signal.tp_distance;
  }

void TryEntry()
  {
   int direction = g_pending_dir;
   double lots = 0.0;
   string detail = "";
   string reason = g_guard.CheckEntry(g_state, direction, g_pending_sl, lots, detail);
   if(reason != "")
     {
      g_journal.Write("rejected", direction, 0, 0.0, lots, g_pending_sl, g_pending_tp, reason,
                      detail);
      g_pending_dir = 0;
      return;
     }
   SendResult result = g_exec.Open(direction, lots, g_pending_sl, g_pending_tp,
                                   "fxlab " + g_cfg.strategy_version);
   if(result == SEND_MARKET_CLOSED)
      return;
   g_pending_dir = 0;
  }

//+------------------------------------------------------------------+
string DealReason(const long reason, const string comment)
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

//--- Journal every fill of this EA's positions (opening and closing deals).
void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request,
                        const MqlTradeResult &result)
  {
   if(g_config_halted || trans.type != TRADE_TRANSACTION_DEAL_ADD || !HistoryDealSelect(trans.deal))
      return;
   if(HistoryDealGetInteger(trans.deal, DEAL_MAGIC) != g_cfg.magic
      || HistoryDealGetString(trans.deal, DEAL_SYMBOL) != _Symbol)
      return;
   long entry = HistoryDealGetInteger(trans.deal, DEAL_ENTRY);
   int direction = HistoryDealGetInteger(trans.deal, DEAL_TYPE) == DEAL_TYPE_BUY ? 1 : -1;
   string detail = "position=" + IntegerToString(HistoryDealGetInteger(trans.deal, DEAL_POSITION_ID))
                   + " profit=" + DoubleToString(HistoryDealGetDouble(trans.deal, DEAL_PROFIT), 2)
                   + " commission="
                   + DoubleToString(HistoryDealGetDouble(trans.deal, DEAL_COMMISSION), 2)
                   + " swap=" + DoubleToString(HistoryDealGetDouble(trans.deal, DEAL_SWAP), 2)
                   + " balance=" + DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2);
   g_journal.Write(entry == DEAL_ENTRY_IN ? "deal_in" : "deal_out", direction, (long)trans.deal,
                   HistoryDealGetDouble(trans.deal, DEAL_PRICE),
                   HistoryDealGetDouble(trans.deal, DEAL_VOLUME),
                   HistoryDealGetDouble(trans.deal, DEAL_SL), HistoryDealGetDouble(trans.deal, DEAL_TP),
                   DealReason(HistoryDealGetInteger(trans.deal, DEAL_REASON),
                              HistoryDealGetString(trans.deal, DEAL_COMMENT)),
                   detail);
  }
//+------------------------------------------------------------------+
