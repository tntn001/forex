//+------------------------------------------------------------------+
//| ConfigLoader.mqh - reads and checks a strategy .cfg (section 8.3).|
//|                                                                   |
//| The file is flat ASCII key=value lines, each ending in "\n". The  |
//| last line is checksum_sha256=<hex>, the SHA-256 of every byte     |
//| above it (fxlab.export.package). Any problem returns a reason and |
//| the EA stays Halted: it never trades on a doubtful configuration. |
//+------------------------------------------------------------------+
#ifndef FXLAB_CONFIGLOADER_MQH
#define FXLAB_CONFIGLOADER_MQH

#include "Common.mqh"

#define FXLAB_SCHEMA_VERSION 1
#define FXLAB_MAGIC_MIN      230000000  // RK-11 range of FX Lab magic numbers
#define FXLAB_MAGIC_MAX      231000000

struct StrategyConfig
  {
   string            strategy_id;
   string            strategy_version;
   string            config_hash;
   string            symbol;
   string            mode;          // tester | demo | live
   long              account_login; // 0: any account (tester only)
   datetime          expires_utc;
   long              magic;
   string            ea_min_version;
   //--- trend family rules (fxlab.rules.trend)
   int               fast;
   int               slow;
   int               adx_period;
   double            adx_min;
   int               atr_period;
   double            sl_mult;
   double            tp_mult;
  };

//--- Keys a schema-1 file must hold, each exactly once; value "" = a marker line ("key").
string g_cfg_keys[] =
  {
   "schema_version", "strategy_id", "strategy_version", "config_hash", "symbol", "timeframe",
   "mode", "account_login", "expires_utc", "magic", "ea_min_version",
   "rule.entry=ema_cross", "rule.entry.fast", "rule.entry.slow",
   "rule.filter=adx", "rule.filter.adx_period", "rule.filter.adx_min",
   "rule.sl=atr", "rule.sl.period", "rule.sl.mult", "rule.tp=atr", "rule.tp.mult"
  };

string HexSha256(const uchar &data[], const int count)
  {
   uchar body[], key[], hash[];
   ArrayCopy(body, data, 0, 0, count);
   if(CryptEncode(CRYPT_HASH_SHA256, body, key, hash) != 32)
      return("");
   string hex = "";
   for(int i = 0; i < 32; i++)
      hex += StringFormat("%02x", hash[i]);
   return(hex);
  }

//--- -1, 0, 1 like strcmp for "major.minor.patch".
int CompareSemver(const string a, const string b)
  {
   string pa[], pb[];
   if(StringSplit(a, '.', pa) != 3 || StringSplit(b, '.', pb) != 3)
      return(-2);
   for(int i = 0; i < 3; i++)
     {
      long x = StringToInteger(pa[i]), y = StringToInteger(pb[i]);
      if(x != y)
         return(x < y ? -1 : 1);
     }
   return(0);
  }

bool IsInteger(const string text)
  {
   int n = StringLen(text);
   if(n == 0)
      return(false);
   for(int i = 0; i < n; i++)
     {
      ushort c = StringGetCharacter(text, i);
      if(c < '0' || c > '9')
         return(false);
     }
   return(true);
  }

bool IsNumber(const string text)
  {
   string parts[];
   int n = StringSplit(text, '.', parts);
   if(n == 1)
      return(IsInteger(parts[0]));
   return(n == 2 && IsInteger(parts[0]) && IsInteger(parts[1]));
  }

//--- "2027-03-01T00:00:00Z" -> datetime; 0 if malformed.
datetime ParseUtc(const string text)
  {
   if(StringLen(text) != 20 || StringGetCharacter(text, 10) != 'T'
      || StringGetCharacter(text, 19) != 'Z')
      return(0);
   string value = StringSubstr(text, 0, 19);
   StringReplace(value, "-", ".");
   StringReplace(value, "T", " ");
   return(StringToTime(value));
  }

//+------------------------------------------------------------------+
//| Loads `name` (relative to the fxapp strategies folder) into cfg.  |
//| Returns "" when the file is valid, else the reason it is not.     |
//+------------------------------------------------------------------+
string LoadConfig(const string name, StrategyConfig &cfg)
  {
   uchar bytes[];
   if(name == "" || !FxReadBytes(FxRoot() + "strategies\\" + name, bytes))
      return("config_missing");
   int size = ArraySize(bytes);
   if(size == 0 || bytes[size - 1] != '\n')
      return("config_format");
   //--- split into lines; every byte must be printable ASCII
   string lines[];
   int starts[];
   int count = 0, start = 0;
   for(int i = 0; i < size; i++)
     {
      if(bytes[i] == '\n')
        {
         ArrayResize(lines, count + 1, 32);
         ArrayResize(starts, count + 1, 32);
         lines[count] = CharArrayToString(bytes, start, i - start, CP_ACP);
         starts[count] = start;
         count++;
         start = i + 1;
        }
      else
         if(bytes[i] < 32 || bytes[i] > 126)
            return("config_format");
     }
   //--- checksum over every byte before the last line
   string last = lines[count - 1];
   if(StringFind(last, "checksum_sha256=") != 0)
      return("checksum_missing");
   string expected = StringSubstr(last, 16);
   if(HexSha256(bytes, starts[count - 1]) != expected)
      return("checksum_mismatch");
   //--- every key exactly once, no other key
   string values[];
   bool seen[];
   int nkeys = ArraySize(g_cfg_keys);
   ArrayResize(values, nkeys);
   ArrayResize(seen, nkeys);
   ArrayInitialize(seen, false);
   for(int l = 0; l < count - 1; l++)
     {
      int found = -1;
      for(int k = 0; k < nkeys && found < 0; k++)
        {
         string key = g_cfg_keys[k];
         if(StringFind(key, "=") > 0)
           {
            if(lines[l] == key)
               found = k;
           }
         else
            if(StringFind(lines[l], key + "=") == 0)
               found = k;
        }
      if(found < 0)
         return("config_unknown_line:" + lines[l]);
      if(seen[found])
         return("config_duplicate:" + g_cfg_keys[found]);
      seen[found] = true;
      string key = g_cfg_keys[found];
      values[found] = StringFind(key, "=") > 0 ? "" : StringSubstr(lines[l], StringLen(key) + 1);
     }
   for(int k = 0; k < nkeys; k++)
      if(!seen[k])
         return("config_missing_key:" + g_cfg_keys[k]);
   //--- values
   if(values[0] != IntegerToString(FXLAB_SCHEMA_VERSION))
      return("schema_version");
   cfg.strategy_id = values[1];
   cfg.strategy_version = values[2];
   cfg.config_hash = values[3];
   cfg.symbol = values[4];
   if(cfg.symbol != _Symbol)
      return("symbol_mismatch");
   if(values[5] != "H1" || _Period != PERIOD_H1)
      return("timeframe_mismatch");
   cfg.mode = values[6];
   if(cfg.mode != "tester" && cfg.mode != "demo" && cfg.mode != "live")
      return("mode_unknown");
   if(!IsInteger(values[7]))
      return("account_login_format");
   cfg.account_login = StringToInteger(values[7]);
   cfg.expires_utc = ParseUtc(values[8]);
   if(cfg.expires_utc == 0)
      return("expires_format");
   if(!IsInteger(values[9]))
      return("magic_format");
   cfg.magic = StringToInteger(values[9]);
   if(cfg.magic < FXLAB_MAGIC_MIN || cfg.magic >= FXLAB_MAGIC_MAX)
      return("magic_range");
   cfg.ea_min_version = values[10];
   int cmp = CompareSemver(cfg.ea_min_version, FXLAB_EA_VERSION);
   if(cmp == -2)
      return("ea_min_version_format");
   if(cmp > 0)
      return("ea_too_old");
   for(int k = 12; k < nkeys; k++)
      if(values[k] != "" && !IsNumber(values[k]))
         return("rule_value:" + g_cfg_keys[k]);
   cfg.fast = (int)StringToInteger(values[12]);
   cfg.slow = (int)StringToInteger(values[13]);
   cfg.adx_period = (int)StringToInteger(values[15]);
   cfg.adx_min = StringToDouble(values[16]);
   cfg.atr_period = (int)StringToInteger(values[18]);
   cfg.sl_mult = StringToDouble(values[19]);
   cfg.tp_mult = StringToDouble(values[21]);
   if(cfg.fast < 1 || cfg.fast >= cfg.slow || cfg.adx_period < 1 || cfg.atr_period < 1
      || cfg.sl_mult <= 0.0 || cfg.tp_mult <= 0.0)
      return("rule_invalid");  // FR-23: a rule without a stop-loss cannot load
   return("");
  }

//+------------------------------------------------------------------+
//| Expiry (FR-82) and the account the file is tied to (RK-12).       |
//+------------------------------------------------------------------+
string CheckDeployment(const StrategyConfig &cfg)
  {
   if(TimeGMT() >= cfg.expires_utc)
      return("expired");
   bool tester = MQLInfoInteger(MQL_TESTER) != 0;
   long trade_mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(cfg.mode == "tester" && !tester)
      return("account_mode");
   if(cfg.mode == "demo" && trade_mode != ACCOUNT_TRADE_MODE_DEMO)
      return("account_mode");
   if(cfg.mode == "live" && (tester || trade_mode != ACCOUNT_TRADE_MODE_REAL))
      return("account_mode");
   if(cfg.mode != "tester" && cfg.account_login == 0)
      return("account_login");
   if(cfg.account_login != 0 && cfg.account_login != AccountInfoInteger(ACCOUNT_LOGIN))
      return("account_login");
   return("");
  }

#endif
//+------------------------------------------------------------------+
