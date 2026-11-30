//+------------------------------------------------------------------+
//| FxLabExportIndicators.mq5                                         |
//| Exports closed H1 bars and built-in indicator values to CSV so    |
//| the Python indicators can be checked against MT5 (FR-25, M2).     |
//| Read-only: this script never trades.                              |
//| Output: <Common>\Files\fxapp\parity\indicators_<SYMBOL>_H1.csv    |
//| Columns must match fxlab.indicators.parity.EXPORT_COLUMNS.        |
//+------------------------------------------------------------------+
#property copyright   "FX Lab"
#property version     "1.00"
#property description "Export H1 bars and iMA/iRSI/iATR/iADX/iBands values for parity checks."
#property script_show_inputs

input string InpSymbols = "EURUSD,USDJPY,AUDUSD,GBPUSD"; // Symbols, comma separated
input int    InpBars    = 20000;                         // Closed bars to export per symbol

#define N_COLUMNS 13
#define WAIT_STEPS 300   // x 100 ms: time allowed for indicators to calculate

#define HEADER "time_utc,open,high,low,close,sma_20,ema_21,ema_89,smma_20,lwma_20,rsi_14,atr_14,adx_14,pdi_14,mdi_14,bb_upper_20_2,bb_mid_20_2,bb_lower_20_2"

//--- Copies `count` closed values (oldest first) of one indicator buffer into out[offset..].
bool CopyColumn(const int handle, const int buffer, const int count, double &out[], const int offset)
  {
   double values[];
   ArraySetAsSeries(values, false);
   for(int step = 0; step < WAIT_STEPS && !IsStopped(); step++)
     {
      if(BarsCalculated(handle) > count && CopyBuffer(handle, buffer, 1, count, values) == count)
        {
         for(int i = 0; i < count; i++)
            out[offset + i] = values[i];
         return(true);
        }
      Sleep(100);
     }
   return(false);
  }

bool ExportSymbol(const string symbol, const int wanted)
  {
   if(!SymbolSelect(symbol, true))
     {
      PrintFormat("FxLab: unknown symbol %s", symbol);
      return(false);
     }
   int handles[9];
   handles[0] = iMA(symbol, PERIOD_H1, 20, 0, MODE_SMA, PRICE_CLOSE);
   handles[1] = iMA(symbol, PERIOD_H1, 21, 0, MODE_EMA, PRICE_CLOSE);
   handles[2] = iMA(symbol, PERIOD_H1, 89, 0, MODE_EMA, PRICE_CLOSE);
   handles[3] = iMA(symbol, PERIOD_H1, 20, 0, MODE_SMMA, PRICE_CLOSE);
   handles[4] = iMA(symbol, PERIOD_H1, 20, 0, MODE_LWMA, PRICE_CLOSE);
   handles[5] = iRSI(symbol, PERIOD_H1, 14, PRICE_CLOSE);
   handles[6] = iATR(symbol, PERIOD_H1, 14);
   handles[7] = iADX(symbol, PERIOD_H1, 14);
   handles[8] = iBands(symbol, PERIOD_H1, 20, 0, 2.0, PRICE_CLOSE);
   //--- (handle index, buffer) per CSV column, in HEADER order
   const int col_handle[N_COLUMNS] = {0, 1, 2, 3, 4, 5, 6, 7, 7, 7, 8, 8, 8};
   const int col_buffer[N_COLUMNS] = {0, 0, 0, 0, 0, 0, 0, MAIN_LINE, PLUSDI_LINE, MINUSDI_LINE,
                                      UPPER_BAND, BASE_LINE, LOWER_BAND};
   bool ok = true;
   for(int h = 0; h < 9; h++)
      if(handles[h] == INVALID_HANDLE)
         ok = false;

   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   double data[];
   int count = 0;
   if(ok)
     {
      //--- Start at shift 1: the forming bar is never exported.
      count = CopyRates(symbol, PERIOD_H1, 1, wanted, rates);
      ok = count > 0 && ArrayResize(data, N_COLUMNS * count) == N_COLUMNS * count;
     }
   for(int c = 0; ok && c < N_COLUMNS; c++)
      ok = CopyColumn(handles[col_handle[c]], col_buffer[c], count, data, c * count);
   //--- A new bar during the copy would shift the columns against the rates: reject.
   if(ok && iTime(symbol, PERIOD_H1, 1) != rates[count - 1].time)
     {
      PrintFormat("FxLab: new bar arrived while exporting %s, run the script again", symbol);
      ok = false;
     }
   for(int h = 0; h < 9; h++)
      if(handles[h] != INVALID_HANDLE)
         IndicatorRelease(handles[h]);
   if(!ok)
     {
      PrintFormat("FxLab: export failed for %s (error %d)", symbol, GetLastError());
      return(false);
     }

   FolderCreate("fxapp", FILE_COMMON);
   FolderCreate("fxapp\\parity", FILE_COMMON);
   string final_name = "fxapp\\parity\\indicators_" + symbol + "_H1.csv";
   string temp_name  = final_name + ".tmp";
   int file = FileOpen(temp_name, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(file == INVALID_HANDLE)
     {
      PrintFormat("FxLab: cannot open %s (error %d)", temp_name, GetLastError());
      return(false);
     }
   FileWriteString(file, HEADER + "\n");
   for(int i = 0; i < count; i++)
     {
      //--- time is the server wall clock in seconds; Python converts it to UTC.
      string line = IntegerToString((long)rates[i].time) + ","
                    + DoubleToString(rates[i].open, 8) + ","
                    + DoubleToString(rates[i].high, 8) + ","
                    + DoubleToString(rates[i].low, 8) + ","
                    + DoubleToString(rates[i].close, 8);
      for(int c = 0; c < N_COLUMNS; c++)
        {
         double v = data[c * count + i];
         line += "," + (v == EMPTY_VALUE ? "" : DoubleToString(v, 10));
        }
      FileWriteString(file, line + "\n");
     }
   FileClose(file);
   if(!FileMove(temp_name, FILE_COMMON, final_name, FILE_COMMON | FILE_REWRITE))
     {
      PrintFormat("FxLab: cannot move %s (error %d)", temp_name, GetLastError());
      return(false);
     }
   PrintFormat("FxLab: exported %d bars of %s", count, symbol);
   return(true);
  }

void OnStart()
  {
   string symbols[];
   int n = StringSplit(InpSymbols, ',', symbols);
   int done = 0;
   for(int i = 0; i < n && !IsStopped(); i++)
     {
      StringTrimLeft(symbols[i]);
      StringTrimRight(symbols[i]);
      if(ExportSymbol(symbols[i], InpBars))
         done++;
     }
   PrintFormat("FxLab: indicator export finished, %d of %d symbols", done, n);
  }
//+------------------------------------------------------------------+
