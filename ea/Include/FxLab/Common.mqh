//+------------------------------------------------------------------+
//| Common.mqh - FX Lab EA: shared folders, file helpers, Journal.    |
//|                                                                   |
//| Every file lives under MT5's Common\Files (FILE_COMMON), in       |
//| fxapp\ (live and demo) or fxapp\tester\ (Strategy Tester), so a   |
//| test run never reads or writes the files of a running EA.         |
//+------------------------------------------------------------------+
#ifndef FXLAB_COMMON_MQH
#define FXLAB_COMMON_MQH

#define FXLAB_EA_VERSION "1.0.0"

string FxRoot()
  {
   return(MQLInfoInteger(MQL_TESTER) ? "fxapp\\tester\\" : "fxapp\\");
  }

//--- Creates every folder of `path` (relative to Common\Files).
void FxCreateFolders(const string path)
  {
   string parts[];
   int n = StringSplit(path, '\\', parts);
   string current = "";
   for(int i = 0; i < n; i++)
     {
      if(parts[i] == "")
         continue;
      current = current == "" ? parts[i] : current + "\\" + parts[i];
      FolderCreate(current, FILE_COMMON);
     }
  }

//--- Whole file as bytes; false if it cannot be read.
bool FxReadBytes(const string name, uchar &bytes[])
  {
   ArrayResize(bytes, 0);
   int file = FileOpen(name, FILE_READ | FILE_BIN | FILE_COMMON | FILE_SHARE_READ);
   if(file == INVALID_HANDLE)
      return(false);
   ulong size = FileSize(file);
   uint read = size > 0 ? FileReadArray(file, bytes, 0, (int)size) : 0;
   FileClose(file);
   return(read == size);
  }

//--- Writes `text` (ASCII) to `name` through a temporary file, so a reader never sees half.
bool FxWriteAtomic(const string name, const string text)
  {
   string tmp = name + ".tmp";
   int file = FileOpen(tmp, FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(file == INVALID_HANDLE)
      return(false);
   uchar bytes[];
   int n = StringToCharArray(text, bytes, 0, WHOLE_ARRAY, CP_ACP) - 1;  // drop the trailing 0
   bool ok = n <= 0 || FileWriteArray(file, bytes, 0, n) == (uint)n;
   FileClose(file);
   return(ok && FileMove(tmp, FILE_COMMON, name, FILE_COMMON | FILE_REWRITE));
  }

string FxClean(const string text)
  {
   string out = text;
   StringReplace(out, ",", ";");
   StringReplace(out, "\r", " ");
   StringReplace(out, "\n", " ");
   return(out);
  }

//+------------------------------------------------------------------+
//| Journal: one CSV row per event, flushed at once (FR-53).          |
//| Times are server seconds; the app converts them to UTC.           |
//+------------------------------------------------------------------+
class CJournal
  {
private:
   int               m_file;
public:
                     CJournal(void) : m_file(INVALID_HANDLE) {}
                    ~CJournal(void) { Close(); }
   bool              Open(const string stem);
   void              Close(void);
   void              Write(const string event, const int direction, const long ticket,
                           const double price, const double volume, const double sl,
                           const double tp, const string reason, const string detail);
   void              Event(const string event, const string reason, const string detail = "")
     { Write(event, 0, 0, 0.0, 0.0, 0.0, 0.0, reason, detail); }
  };

bool CJournal::Open(const string stem)
  {
   string folder = FxRoot() + "journal";
   FxCreateFolders(folder);
   string name = folder + "\\" + stem + ".csv";
   m_file = FileOpen(name, FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON
                     | FILE_SHARE_READ);
   if(m_file == INVALID_HANDLE)
     {
      PrintFormat("FxLab: cannot open journal %s (error %d)", name, GetLastError());
      return(false);
     }
   if(FileSize(m_file) == 0)
      FileWriteString(m_file, "time,event,direction,ticket,price,volume,sl,tp,reason,detail\n");
   FileSeek(m_file, 0, SEEK_END);
   return(true);
  }

void CJournal::Close(void)
  {
   if(m_file != INVALID_HANDLE)
      FileClose(m_file);
   m_file = INVALID_HANDLE;
  }

void CJournal::Write(const string event, const int direction, const long ticket,
                     const double price, const double volume, const double sl,
                     const double tp, const string reason, const string detail)
  {
   string line = IntegerToString((long)TimeCurrent()) + "," + event + ","
                 + IntegerToString(direction) + "," + IntegerToString(ticket) + ","
                 + DoubleToString(price, 8) + "," + DoubleToString(volume, 2) + ","
                 + DoubleToString(sl, 8) + "," + DoubleToString(tp, 8) + ","
                 + FxClean(reason) + "," + FxClean(detail);
   if(m_file == INVALID_HANDLE)
     {
      Print("FxLab journal (not open): ", line);
      return;
     }
   FileWriteString(m_file, line + "\n");
   FileFlush(m_file);
  }

#endif
//+------------------------------------------------------------------+
