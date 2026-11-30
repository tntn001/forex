//+------------------------------------------------------------------+
//| RiskGuard.mqh - hard limits checked before every order (6.2).     |
//|                                                                   |
//| The limits are EA inputs, never part of the strategy file, so a   |
//| wrong strategy cannot loosen them. A veto returns the reason that |
//| goes to the Journal; the order is not sent.                       |
//+------------------------------------------------------------------+
#ifndef FXLAB_RISKGUARD_MQH
#define FXLAB_RISKGUARD_MQH

#include "StateStore.mqh"

#define FXLAB_KILL_SWITCH_GV "FXLAB_KILL_SWITCH"

struct RiskLimits
  {
   double            risk_fraction;      // RK-01 of equity, at the SL, commission included
   double            daily_loss;         // RK-02 of the server day's opening equity
   double            max_drawdown;       // RK-03 from peak equity: close and halt
   double            drawdown_warning;   // RK-03a
   int               max_positions_ea;   // RK-04
   int               max_positions_account;
   double            max_lot;            // RK-05
   int               max_spread_points;  // RK-06
   int               deviation_points;   // RK-07
   int               min_sl_points;      // RK-08, on top of the broker's stop level
   int               friday_block_hours; // RK-09
   double            commission_side;    // per lot per side, for sizing
  };

class CRiskGuard
  {
private:
   RiskLimits        m_limits;
   long              m_magic;
   datetime          m_blackout_from[];
   datetime          m_blackout_to[];
   bool              m_blackout_invalid;
   double            ValuePerPriceUnit(const double price);
public:
   string            Validate(const RiskLimits &limits);
   void              Init(const RiskLimits &limits, const long magic);
   bool              KillSwitch(void);
   string            LoadBlackout(void);
   bool              InBlackout(const datetime t);
   int               OwnPositions(void);
   double            CommissionMoney(const double lots);
   double            SizeLots(const double equity, const double sl_distance, const double price,
                              string &reason);
   string            CheckEntry(const RiskState &state, const int direction,
                                const double sl_distance, double &lots, string &detail);
  };

//--- "" when the inputs are usable, else what is wrong with them.
string CRiskGuard::Validate(const RiskLimits &l)
  {
   if(l.risk_fraction <= 0.0 || l.risk_fraction > 0.10)
      return("RK-01 risk per trade must be in (0, 10%]");
   if(l.daily_loss <= 0.0 || l.daily_loss > 1.0)
      return("RK-02 daily loss must be in (0, 100%]");
   if(l.max_drawdown <= 0.0 || l.max_drawdown > 1.0)
      return("RK-03 drawdown must be in (0, 100%]");
   if(l.drawdown_warning <= 0.0 || l.drawdown_warning >= l.max_drawdown)
      return("RK-03a warning must be in (0, RK-03)");
   if(l.max_positions_ea < 1 || l.max_positions_account < l.max_positions_ea)
      return("RK-04 position limits invalid");
   if(l.max_lot <= 0.0)
      return("RK-05 maximum lot must be positive");
   if(l.max_spread_points < 0 || l.deviation_points < 0 || l.min_sl_points < 0)
      return("RK-06..08 point limits must not be negative");
   if(l.friday_block_hours < 0 || l.friday_block_hours > 24)
      return("RK-09 Friday block must be 0..24 hours");
   if(l.commission_side < 0.0)
      return("commission must not be negative");
   return("");
  }

void CRiskGuard::Init(const RiskLimits &limits, const long magic)
  {
   m_limits = limits;
   m_magic = magic;
   m_blackout_invalid = false;
  }

//--- RK-13: a flag file or a terminal global variable freezes new entries of every EA.
bool CRiskGuard::KillSwitch(void)
  {
   if(FileIsExist(FxRoot() + "kill_switch", FILE_COMMON))
      return(true);
   return(GlobalVariableCheck(FXLAB_KILL_SWITCH_GV) && GlobalVariableGet(FXLAB_KILL_SWITCH_GV) != 0.0);
  }

//--- RK-10: fxapp\blackout.txt, one "YYYY.MM.DD HH:MI,YYYY.MM.DD HH:MI[,label]" window per
//--- line in server time ('#' comments). A malformed file blocks every entry.
string CRiskGuard::LoadBlackout(void)
  {
   ArrayResize(m_blackout_from, 0);
   ArrayResize(m_blackout_to, 0);
   m_blackout_invalid = false;
   string name = FxRoot() + "blackout.txt";
   if(!FileIsExist(name, FILE_COMMON))
      return("");
   uchar bytes[];
   if(!FxReadBytes(name, bytes))
     {
      m_blackout_invalid = true;
      return("blackout file unreadable");
     }
   string lines[];
   int n = StringSplit(CharArrayToString(bytes, 0, ArraySize(bytes), CP_ACP), '\n', lines);
   for(int i = 0; i < n; i++)
     {
      string line = lines[i];
      StringTrimLeft(line);
      StringTrimRight(line);
      if(line == "" || StringGetCharacter(line, 0) == '#')
         continue;
      string parts[];
      int k = StringSplit(line, ',', parts);
      datetime from = k >= 2 && StringLen(parts[0]) == 16 ? StringToTime(parts[0]) : 0;
      datetime to = k >= 2 && StringLen(parts[1]) == 16 ? StringToTime(parts[1]) : 0;
      if(from == 0 || to <= from)
        {
         m_blackout_invalid = true;
         return("blackout line " + IntegerToString(i + 1) + " invalid: " + line);
        }
      int m = ArraySize(m_blackout_from);
      ArrayResize(m_blackout_from, m + 1);
      ArrayResize(m_blackout_to, m + 1);
      m_blackout_from[m] = from;
      m_blackout_to[m] = to;
     }
   return("");
  }

bool CRiskGuard::InBlackout(const datetime t)
  {
   if(m_blackout_invalid)
      return(true);
   for(int i = 0; i < ArraySize(m_blackout_from); i++)
      if(t >= m_blackout_from[i] && t < m_blackout_to[i])
         return(true);
   return(false);
  }

int CRiskGuard::OwnPositions(void)
  {
   int n = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
      if(PositionGetSymbol(i) == _Symbol && PositionGetInteger(POSITION_MAGIC) == m_magic)
         n++;
   return(n);
  }

//--- Account-currency value of a 1.0 price move on 1 lot (fxlab.backtest.costs).
double CRiskGuard::ValuePerPriceUnit(const double price)
  {
   string account = AccountInfoString(ACCOUNT_CURRENCY);
   double contract = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE);
   if(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT) == account)
      return(contract);
   if(SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE) == account)
      return(contract / price);
   return(-1.0);
  }

//--- One side's commission, rounded up to the cent like the broker.
double CRiskGuard::CommissionMoney(const double lots)
  {
   return(MathCeil(NormalizeDouble(lots * m_limits.commission_side * 100.0, 6)) / 100.0);
  }

//--- RK-01 and RK-05 (fxlab.backtest.sizing): lots, or 0 with the reason.
double CRiskGuard::SizeLots(const double equity, const double sl_distance, const double price,
                            string &reason)
  {
   if(sl_distance <= 0.0)
     { reason = "sl_missing"; return(0.0); }
   if(equity <= 0.0)
     { reason = "no_equity"; return(0.0); }
   double value = ValuePerPriceUnit(price);
   if(value <= 0.0)
     { reason = "no_conversion"; return(0.0); }
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double move = sl_distance * value;
   double budget = equity * m_limits.risk_fraction;
   double steps = MathFloor(budget / (move + 2.0 * m_limits.commission_side) / step + 1e-9);
   steps = MathMin(steps, MathFloor(MathMin(vmax, m_limits.max_lot) / step + 1e-9));
   while(steps > 0 && steps * step * move + 2.0 * CommissionMoney(steps * step) > budget + 1e-9)
      steps--;
   double lots = NormalizeDouble(steps * step, 8);
   if(lots < vmin - 1e-9)
     { reason = "risk_too_high"; return(0.0); }
   return(lots);
  }

//+------------------------------------------------------------------+
//| Every pre-trade limit, cheapest first. "" = allowed, with lots.   |
//+------------------------------------------------------------------+
string CRiskGuard::CheckEntry(const RiskState &state, const int direction,
                              const double sl_distance, double &lots, string &detail)
  {
   lots = 0.0;
   detail = "";
   datetime now = TimeCurrent();
   if(KillSwitch())
      return("kill_switch");                                        // RK-13
   if(state.halted)
      return("halted");                                             // RK-03
   if(state.daily_blocked)
      return("daily_loss");                                         // RK-02
   if(InBlackout(now))
      return(m_blackout_invalid ? "blackout_invalid" : "blackout"); // RK-10
   MqlDateTime t;
   TimeToStruct(now, t);
   if(t.day_of_week == 5 && t.hour >= 24 - m_limits.friday_block_hours)
      return("weekend_block");                                      // RK-09
   if(OwnPositions() >= m_limits.max_positions_ea)
      return("position_open");                                      // RK-04 per EA
   if(PositionsTotal() >= m_limits.max_positions_account)
      return("account_positions");                                  // RK-04 account
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   long spread = (long)MathRound((ask - bid) / _Point);
   detail = "spread=" + IntegerToString(spread);
   if(spread > m_limits.max_spread_points)
      return("spread_too_wide");                                    // RK-06
   double price = direction > 0 ? ask : bid;
   long stops = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   long freeze = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL);
   double min_sl = (MathMax(stops, freeze) + m_limits.min_sl_points) * _Point;
   if(sl_distance <= 0.0)
      return("sl_missing");                                         // RK-08
   if(sl_distance < min_sl)
      return("sl_too_close");                                       // RK-08
   string reason = "";
   lots = SizeLots(AccountInfoDouble(ACCOUNT_EQUITY), sl_distance, price, reason);
   if(lots <= 0.0)
      return(reason);                                               // RK-01, RK-05
   double margin = 0.0;
   ENUM_ORDER_TYPE type = direction > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   if(!OrderCalcMargin(type, _Symbol, lots, price, margin)
      || margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE))
     {
      lots = 0.0;
      return("margin");
     }
   detail += " margin=" + DoubleToString(margin, 2);
   return("");
  }

#endif
//+------------------------------------------------------------------+
