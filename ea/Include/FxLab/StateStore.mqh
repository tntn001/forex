//+------------------------------------------------------------------+
//| StateStore.mqh - risk state that must survive a restart.          |
//|                                                                   |
//| Peak equity (RK-03), the server day and its opening equity        |
//| (RK-02), the RK-03 halt and the last processed bar (no second     |
//| entry for a bar after a restart). Saved as key=value lines in     |
//| fxapp\state\<config>.state, replaced atomically on every change.  |
//+------------------------------------------------------------------+
#ifndef FXLAB_STATESTORE_MQH
#define FXLAB_STATESTORE_MQH

#include "Common.mqh"

struct RiskState
  {
   double            peak_equity;
   int               day;              // server date as yyyymmdd
   double            day_start_equity;
   bool              daily_blocked;
   bool              halted;           // RK-03: only a person clears it
   string            halt_reason;
   bool              dd_warned;        // RK-03a raised since the last new peak
   datetime          last_bar;
  };

class CStateStore
  {
private:
   string            m_name;
public:
   void              Init(const string stem);
   bool              Load(RiskState &state);
   bool              Save(const RiskState &state);
  };

void CStateStore::Init(const string stem)
  {
   string folder = FxRoot() + "state";
   FxCreateFolders(folder);
   m_name = folder + "\\" + stem + ".state";
  }

//--- True when a saved state was found and read into `state`.
bool CStateStore::Load(RiskState &state)
  {
   uchar bytes[];
   if(!FileIsExist(m_name, FILE_COMMON) || !FxReadBytes(m_name, bytes))
      return(false);
   string text = CharArrayToString(bytes, 0, ArraySize(bytes), CP_ACP);
   string lines[];
   int n = StringSplit(text, '\n', lines);
   int found = 0;
   for(int i = 0; i < n; i++)
     {
      int eq = StringFind(lines[i], "=");
      if(eq <= 0)
         continue;
      string key = StringSubstr(lines[i], 0, eq), value = StringSubstr(lines[i], eq + 1);
      found++;
      if(key == "peak_equity")
         state.peak_equity = StringToDouble(value);
      else if(key == "day")
         state.day = (int)StringToInteger(value);
      else if(key == "day_start_equity")
         state.day_start_equity = StringToDouble(value);
      else if(key == "daily_blocked")
         state.daily_blocked = value == "1";
      else if(key == "halted")
         state.halted = value == "1";
      else if(key == "halt_reason")
         state.halt_reason = value;
      else if(key == "dd_warned")
         state.dd_warned = value == "1";
      else if(key == "last_bar")
         state.last_bar = (datetime)StringToInteger(value);
      else
         found--;
     }
   return(found > 0);
  }

bool CStateStore::Save(const RiskState &state)
  {
   string text = "peak_equity=" + DoubleToString(state.peak_equity, 2) + "\n"
                 + "day=" + IntegerToString(state.day) + "\n"
                 + "day_start_equity=" + DoubleToString(state.day_start_equity, 2) + "\n"
                 + "daily_blocked=" + (state.daily_blocked ? "1" : "0") + "\n"
                 + "halted=" + (state.halted ? "1" : "0") + "\n"
                 + "halt_reason=" + FxClean(state.halt_reason) + "\n"
                 + "dd_warned=" + (state.dd_warned ? "1" : "0") + "\n"
                 + "last_bar=" + IntegerToString((long)state.last_bar) + "\n";
   return(FxWriteAtomic(m_name, text));
  }

#endif
//+------------------------------------------------------------------+
