//+------------------------------------------------------------------+
//| Execution.mqh - sends, retries and closes orders through CTrade.  |
//|                                                                   |
//| Transient refusals (requote, price changed, off quotes, timeout,  |
//| too many requests) are retried a few times at the fresh price;    |
//| logic errors are not retried. Every order carries its SL (RK-08). |
//+------------------------------------------------------------------+
#ifndef FXLAB_EXECUTION_MQH
#define FXLAB_EXECUTION_MQH

#include <Trade\Trade.mqh>
#include "Common.mqh"

#define FXLAB_SEND_ATTEMPTS 3

enum SendResult
  {
   SEND_OK,
   SEND_MARKET_CLOSED,  // keep the order queued and try again on a later tick
   SEND_FAILED
  };

class CExecution
  {
private:
   CTrade            m_trade;
   long              m_magic;
   CJournal         *m_journal;
   bool              Transient(const uint retcode);
public:
   void              Init(const long magic, const int deviation_points, CJournal *journal);
   SendResult        Open(const int direction, const double lots, const double sl_distance,
                          const double tp_distance, const string comment);
   bool              CloseAll(const string why);
  };

void CExecution::Init(const long magic, const int deviation_points, CJournal *journal)
  {
   m_magic = magic;
   m_journal = journal;
   m_trade.SetExpertMagicNumber(magic);
   m_trade.SetDeviationInPoints(deviation_points);  // RK-07
   m_trade.SetTypeFillingBySymbol(_Symbol);
   m_trade.LogLevel(LOG_LEVEL_ERRORS);
  }

bool CExecution::Transient(const uint retcode)
  {
   return(retcode == TRADE_RETCODE_REQUOTE || retcode == TRADE_RETCODE_PRICE_CHANGED
          || retcode == TRADE_RETCODE_PRICE_OFF || retcode == TRADE_RETCODE_TIMEOUT
          || retcode == TRADE_RETCODE_TOO_MANY_REQUESTS || retcode == TRADE_RETCODE_CONNECTION);
  }

SendResult CExecution::Open(const int direction, const double lots, const double sl_distance,
                            const double tp_distance, const string comment)
  {
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   for(int attempt = 1; attempt <= FXLAB_SEND_ATTEMPTS; attempt++)
     {
      double price = direction > 0 ? SymbolInfoDouble(_Symbol, SYMBOL_ASK)
                                   : SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double sl = NormalizeDouble(price - direction * sl_distance, digits);
      double tp = NormalizeDouble(price + direction * tp_distance, digits);
      bool sent = direction > 0 ? m_trade.Buy(lots, _Symbol, price, sl, tp, comment)
                                : m_trade.Sell(lots, _Symbol, price, sl, tp, comment);
      uint retcode = m_trade.ResultRetcode();
      if(sent && (retcode == TRADE_RETCODE_DONE || retcode == TRADE_RETCODE_PLACED))
        {
         m_journal.Write("order_sent", direction, (long)m_trade.ResultOrder(), price, lots, sl, tp,
                         "", "attempt=" + IntegerToString(attempt));
         return(SEND_OK);
        }
      if(retcode == TRADE_RETCODE_MARKET_CLOSED)
         return(SEND_MARKET_CLOSED);
      m_journal.Write("order_failed", direction, 0, price, lots, sl, tp,
                      IntegerToString(retcode), m_trade.ResultRetcodeDescription());
      if(!Transient(retcode))
         break;
     }
   return(SEND_FAILED);
  }

//--- Closes this EA's positions; false while one is still open (e.g. session closed).
bool CExecution::CloseAll(const string why)
  {
   bool done = true;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      if(PositionGetSymbol(i) != _Symbol || PositionGetInteger(POSITION_MAGIC) != m_magic)
         continue;
      ulong ticket = (ulong)PositionGetInteger(POSITION_TICKET);
      if(!m_trade.PositionClose(ticket))
        {
         done = false;
         if(m_trade.ResultRetcode() != TRADE_RETCODE_MARKET_CLOSED)
            m_journal.Write("close_failed", 0, (long)ticket, 0.0, 0.0, 0.0, 0.0,
                            IntegerToString(m_trade.ResultRetcode()), why);
        }
     }
   return(done);
  }

#endif
//+------------------------------------------------------------------+
