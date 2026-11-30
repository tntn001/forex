//+------------------------------------------------------------------+
//| SignalEngine.mqh - trend family rules (FR-20), closed bars only.  |
//| Same definition as fxlab.rules.trend and FxLabSpikeEA: EMA cross  |
//| on the bar that just closed, ADX filter on that bar, SL and TP as |
//| ATR multiples of that bar.                                        |
//+------------------------------------------------------------------+
#ifndef FXLAB_SIGNALENGINE_MQH
#define FXLAB_SIGNALENGINE_MQH

#include "ConfigLoader.mqh"

struct Signal
  {
   int               cross;        // +1 / -1: the EMAs crossed on the closed bar (exit trigger)
   int               direction;    // +1 / -1: entry signal (cross that passed the filter)
   double            sl_distance;  // price distance
   double            tp_distance;
   datetime          bar_time;     // open time of the closed bar
  };

class CSignalEngine
  {
private:
   int               m_fast, m_slow, m_adx, m_atr;
   double            m_adx_min, m_sl_mult, m_tp_mult;
   bool              Value(const int handle, const int buffer, const int shift, double &out);
public:
                     CSignalEngine(void) : m_fast(INVALID_HANDLE), m_slow(INVALID_HANDLE),
                     m_adx(INVALID_HANDLE), m_atr(INVALID_HANDLE) {}
                    ~CSignalEngine(void) { Release(); }
   bool              Init(const StrategyConfig &cfg);
   void              Release(void);
   void              Evaluate(Signal &signal);
  };

bool CSignalEngine::Init(const StrategyConfig &cfg)
  {
   m_fast = iMA(_Symbol, PERIOD_H1, cfg.fast, 0, MODE_EMA, PRICE_CLOSE);
   m_slow = iMA(_Symbol, PERIOD_H1, cfg.slow, 0, MODE_EMA, PRICE_CLOSE);
   m_adx = iADX(_Symbol, PERIOD_H1, cfg.adx_period);
   m_atr = iATR(_Symbol, PERIOD_H1, cfg.atr_period);
   m_adx_min = cfg.adx_min;
   m_sl_mult = cfg.sl_mult;
   m_tp_mult = cfg.tp_mult;
   return(m_fast != INVALID_HANDLE && m_slow != INVALID_HANDLE && m_adx != INVALID_HANDLE
          && m_atr != INVALID_HANDLE);
  }

void CSignalEngine::Release(void)
  {
   if(m_fast != INVALID_HANDLE)
      IndicatorRelease(m_fast);
   if(m_slow != INVALID_HANDLE)
      IndicatorRelease(m_slow);
   if(m_adx != INVALID_HANDLE)
      IndicatorRelease(m_adx);
   if(m_atr != INVALID_HANDLE)
      IndicatorRelease(m_atr);
   m_fast = m_slow = m_adx = m_atr = INVALID_HANDLE;
  }

bool CSignalEngine::Value(const int handle, const int buffer, const int shift, double &out)
  {
   double v[];
   if(CopyBuffer(handle, buffer, shift, 1, v) != 1 || v[0] == EMPTY_VALUE)
      return(false);
   out = v[0];
   return(true);
  }

void CSignalEngine::Evaluate(Signal &signal)
  {
   signal.cross = 0;
   signal.direction = 0;
   signal.sl_distance = 0.0;
   signal.tp_distance = 0.0;
   signal.bar_time = iTime(_Symbol, PERIOD_H1, 1);
   double f1, s1, f2, s2;
   if(!Value(m_fast, 0, 1, f1) || !Value(m_slow, 0, 1, s1)
      || !Value(m_fast, 0, 2, f2) || !Value(m_slow, 0, 2, s2))
      return;
   bool above_now = f1 > s1, above_before = f2 > s2;
   if(above_now == above_before)
      return;
   signal.cross = above_now ? 1 : -1;
   double strength, volatility;
   if(Value(m_adx, MAIN_LINE, 1, strength) && Value(m_atr, 0, 1, volatility)
      && strength >= m_adx_min)
     {
      signal.direction = signal.cross;
      signal.sl_distance = m_sl_mult * volatility;
      signal.tp_distance = m_tp_mult * volatility;
     }
  }

#endif
//+------------------------------------------------------------------+
