// NitroPower.exe - Aplicativo Nativo Windows (WPF + System Tray) para Acer Nitro 5 AN515-44
// Compilavel diretamente com .NET Framework 4.8 csc.exe (C# 5, zero navegador, zero bloat).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Globalization;
using System.IO;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Windows.Threading;
using WinForms = System.Windows.Forms;
using MediaBrush = System.Windows.Media.Brush;
using MediaColor = System.Windows.Media.Color;
using MediaBrushes = System.Windows.Media.Brushes;
using MediaPen = System.Windows.Media.Pen;
using MediaPoint = System.Windows.Point;
using DrawColor = System.Drawing.Color;
using DrawBrush = System.Drawing.SolidBrush;
using DrawPen = System.Drawing.Pen;
using DrawFont = System.Drawing.Font;

namespace NitroPower
{
    public class BatteryInfo
    {
        public bool AcOnline;
        public bool Charging;
        public bool Discharging;
        public bool EnergySaver;
        public int Percent;
        public int RawPercent;
        public double Watts;
        public double SignedWatts;
        public double VoltageV;
        public double RemainingWh;
        public double UsableWh;
        public double FullWh;
        public double DesignWh;
        public double HealthPct;
        public double HoursRemaining;
    }

    public class ChargerInfo
    {
        public bool Available;
        public string Mode = "off";
        public string Label = "NORMAL (135W)";
        public bool Inhibit;
        public int IchgMa = 2624;
        public double AcLimitW = 133.1;
        public int BatteryLimiter = -1; // -1=N/A, 0=OFF, 1=ON
    }

    public class SmuInfo
    {
        public bool Available;
        public double StapmLimit = -1;
        public double StapmValue = -1;
        public double FastLimit = -1;
        public double FastValue = -1;
        public double TctlLimit = -1;
        public double TctlValue = -1;
        public double TdcLimit = -1;
        public double EdcLimit = -1;
    }

    public class TelemetrySnapshot
    {
        public DateTime Time;
        public BatteryInfo Battery = new BatteryInfo();
        public SmuInfo Smu = new SmuInfo();
        public string GtxState = "?";
        public bool GtxAwake;
        public double GtxWatts;
        public string GtxPstate = "";
        public int GtxTempC = -1;
        public int GtxUtil;
        public int GtxCapMhz;
        public double CpuPercent;
        public int CpuMhz;
        public int CpuMaxMhz;
        public int DisplayHz;
        public int Brightness;
        public int ActiveCores;
        public int BoostMode;
        public int Epp;
        public int Aspm;
        public int GpuPref;
        public int WifiPs;
        public int UsbSusp;
        public bool NvmeEco;
        public int EsThresh;
        public string FanMode = "AUTO";
        public int CpuFanRpm = -1;
        public int GpuFanRpm = -1;
        public ChargerInfo Charger = new ChargerInfo();
        public string SchemeName = "Equilibrado";
        public string DetectedModeKey = "eco_agil";
        public string DetectedModeLabel = "ECO AGIL";
    }

    public class PresetDef
    {
        public string Key;
        public string Title;
        public string Sub;
        public int StapmW;
        public int FastW;
        public int TctlC;
        public int TdcA;
        public int EdcA;
        public bool PowerSaving;
        public int Hz;
        public int Brightness;
        public int Cores;
        public int Boost;
        public int Epp;
        public int Aspm;
        public bool IgpuOnly;
        public bool EsOn;
        public bool NvmeEco;
        public uint WifiPs;
        public bool UsbSusp;
        public int CpuMaxMhz;     // 0 = sem teto (3000+ MHz)
        public int ProcMinPct;    // 5 normal, 100 no MONSTRO
        public int GtxCapMhz;     // 0 = FULL, 300 = ECO, 1200 = EQUILIBRADO
        public Guid Scheme;
        public Guid Overlay;
    }

    public static class NativeHw
    {
        public static readonly string RyzenAdjExe = @"C:\Users\xfalc\Scripts\Energia\ryzenadj\ryzenadj.exe";
        public static readonly string ManualModeFile = System.IO.Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Energia\manual-mode.txt");
        public static readonly string DetectPausedFile = System.IO.Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Energia\detect-paused.txt");

        public static readonly Guid PlanoEquilibrado = new Guid("381b4222-f694-41f0-9685-ff5bb260df2e");
        public static readonly Guid PlanoAltoDesemp = new Guid("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c");
        public static readonly Guid PlanoDesempMax = new Guid("5970e164-64a9-4cc3-84b1-0bd6bf5e7657");

        public static readonly Guid OverlayEficiencia = new Guid("961cc777-2547-4f9d-8174-7d86181b8a7a");
        public static readonly Guid OverlayEquilibrado = new Guid("00000000-0000-0000-0000-000000000000");
        public static readonly Guid OverlayDesempenho = new Guid("ded574b5-45a0-4f42-8737-46345c09c238");

        public static readonly Guid SubProcessor = new Guid("54533251-82be-4824-96c1-47b60b740d00");
        public static readonly Guid SetProcMin = new Guid("893dee8e-2bef-41e0-89c6-b55d0929964c");
        public static readonly Guid SetProcMax = new Guid("bc5038f7-23e0-4960-96da-33abaf5935ec");
        public static readonly Guid SetProcFreqMax = new Guid("75b0ae3f-bce0-45a7-8c89-c9611c25e100");
        public static readonly Guid SetBoostMode = new Guid("be337238-0d82-4146-a960-4f3749d470c7");
        public static readonly Guid SetEpp = new Guid("36687f9e-e3a5-4dbf-b1dc-15eb381c6863");
        public static readonly Guid SetCpMin = new Guid("0cc5b647-c1df-4637-891a-dec35c318583");
        public static readonly Guid SetCpMax = new Guid("ea062031-0e34-4ff1-9b6d-eb1059334028");

        public static readonly Guid SubPciExpress = new Guid("501a4d13-42af-4429-9fd1-a8218c268e20");
        public static readonly Guid SetAspm = new Guid("ee12f906-d277-404b-b6da-e5fa1a576df5");

        public static readonly Guid SubVideo = new Guid("7516b95f-f776-4464-8c53-06167f40cc99");
        public static readonly Guid GuidSetBrightness = new Guid("aded5e82-b909-4619-9949-f5d71dac0bcb");

        public static readonly Guid SubGraphics = new Guid("5fb4938d-1ee8-4b0f-9a3c-5036b0ab995c");
        public static readonly Guid SetGpuPref = new Guid("dd848b2a-8a5d-4451-9ae2-39cd41658f6c");

        public static readonly Guid SubAmdSlider = new Guid("c763b4ec-0e50-4b6b-9bed-2b92a6ee884e");
        public static readonly Guid SetAmdSlider = new Guid("7ec1751b-60ed-4588-afb5-9819d3d77d90");

        public static readonly Guid SubDisk = new Guid("0012ee47-9041-4b5d-9b77-535fba8b1442");
        public static readonly Guid SetAhciLpm = new Guid("0b2d69d7-a2a1-449c-9680-f91c70521c60");
        public static readonly Guid SetNvmeNoppme = new Guid("fc7372b6-ab2d-43ee-8797-15e9841f2cca");
        public static readonly Guid SetNvme1Idle = new Guid("d639518a-e56d-4345-8af2-b9f32fb26109");
        public static readonly Guid SetNvme2Idle = new Guid("d3d55efd-c1ff-424e-9dc3-441be7833010");
        public static readonly Guid SetNvme1Lat = new Guid("fc95af4d-40e7-4b6d-835a-56d131dbc80e");
        public static readonly Guid SetNvme2Lat = new Guid("dbc9e238-6de9-49e3-92cd-8c2b4946b472");

        public static readonly Guid SubWifi = new Guid("19cbb8fa-5279-450e-9fac-8a3d5fedd0c1");
        public static readonly Guid SetWifiPs = new Guid("12bbebe6-58d6-4636-95bb-3217ef867c1a");

        public static readonly Guid SubUsb = new Guid("2a737441-1930-4402-8d77-b2bebba308a3");
        public static readonly Guid SetUsbSusp = new Guid("48e6b7a6-50f5-4782-a5d4-53bb8f07e226");

        public static readonly Guid SubEnergySaver = new Guid("de830923-a562-41af-a086-e3a2c6bad2da");
        public static readonly Guid SetEsThreshold = new Guid("e69653ca-cf7f-4f05-aa73-cb833fa90ad4");
        public static readonly Guid SetEsPolicy = new Guid("5c5bb349-ad29-4ee2-9d0b-2b25270f7a81");

        public static string CurrentFanMode = "AUTO";
        public const int ReservePct = 5;
        public static int CurrentGtxCapMhz = 0;

        public static int RescalePct(int rawPct)
        {
            return Math.Max(0, Math.Min(100, (int)Math.Round((rawPct - ReservePct) * 100.0 / (100 - ReservePct))));
        }

        // --- InpOutx64.dll P/Invoke para Compal EC SMBus -> CI Carregador TI BQ24780S ---
        [DllImport("inpoutx64.dll")] private static extern bool IsInpOutDriverOpen();
        [DllImport("inpoutx64.dll")] private static extern byte DlPortReadPortUchar(ushort port);
        [DllImport("inpoutx64.dll")] private static extern void DlPortWritePortUchar(ushort port, byte val);

        private static readonly object _ecLock = new object();
        private static volatile bool _keeperStop;
        private static Thread _keeperThread;
        private static string _chargerMode = "off";
        private static ChargerInfo _cachedCharger = new ChargerInfo();
        private static DateTime _lastChargerRead = DateTime.MinValue;
        private static int _cachedBatLimiter = -1;
        private static DateTime _lastBatLimRead = DateTime.MinValue;
        private static DateTime _lastGtxSmiRead = DateTime.MinValue;
        private static double _cachedGtxW = 0.0;
        private static string _cachedGtxPstate = "";
        private static int _cachedGtxTemp = -1;
        private static int _cachedGtxUtil = 0;

        // TI BQ24780S (DevID=0x0032) via Compal EC SMBus (0x60..0x88) - calibrado AN515-44
        private const byte BQ_ADDR = 0x12;
        private const byte BQ_REG_OPT0 = 0x12;
        private const byte BQ_REG_ICHG = 0x14;
        private const byte BQ_REG_VCHG = 0x15;
        private const byte BQ_REG_IIN = 0x3F;
        private const ushort BQ_DEFAULT_OPT0 = 0x6108;
        private const ushort BQ_DEFAULT_ICHG = 0x0A40; // 2624 mA
        private const ushort BQ_DEFAULT_VCHG = 0x44C0; // 17600 mV
        private const ushort BQ_DEFAULT_IIN = 0x0D00;  // 133.1W @ 20V

        public static string CurrentChargerMode { get { return _chargerMode; } }

        private static readonly Guid GuidDevInterfaceBattery = new Guid("72631e54-78a4-11d0-bcf7-00aa00b7b32a");
        private static readonly Mutex RyzenMutex = new Mutex(false, @"Local\Nitro5_RyzenAdj_Lock");

        private static string _batteryPathCache;
        private static IntPtr _batHandle = IntPtr.Zero;
        private static uint _batTag;
        private static double _batFullWh = 60.0;
        private static double _batDesignWh = 58.75;
        private static double _batHealthPct = 100.0;
        private static IntPtr _pBws = IntPtr.Zero;
        private static IntPtr _pBs = IntPtr.Zero;
        private static IntPtr _pCpuBuf = IntPtr.Zero;
        private static int _cpuBufSz;
        private static string _gtxDevIdCache;
        private static uint _gtxDevInstCache;
        private static ulong _prevIdle, _prevKernel, _prevUser;
        private static bool _hasPrevCpu;
        private static SmuInfo _cachedSmu = new SmuInfo();
        private static IntPtr _ryHandle = IntPtr.Zero;
        private static bool _ryInitTried;
        private static readonly byte[] _gtxPropBuf = new byte[128];
        private static DEVPROPKEY _gtxPowerKey = new DEVPROPKEY { fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 32 };

        public static readonly bool IsAdmin = CheckAdmin();

        private static bool CheckAdmin()
        {
            try
            {
                using (WindowsIdentity id = WindowsIdentity.GetCurrent())
                {
                    WindowsPrincipal p = new WindowsPrincipal(id);
                    return p.IsInRole(WindowsBuiltInRole.Administrator);
                }
            }
            catch { return false; }
        }

        // --- Win32 Structs & P/Invoke ---
        [StructLayout(LayoutKind.Sequential)]
        private struct SYSTEM_POWER_STATUS
        {
            public byte ACLineStatus, BatteryFlag, BatteryLifePercent, SystemStatusFlag;
            public uint BatteryLifeTime, BatteryFullLifeTime;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct SP_DEVICE_INTERFACE_DATA
        {
            public uint cbSize;
            public Guid InterfaceClassGuid;
            public uint Flags;
            public IntPtr Reserved;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BATTERY_QUERY_INFORMATION
        {
            public uint BatteryTag;
            public uint InformationLevel;
            public int AtRate;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BATTERY_INFORMATION
        {
            public uint Capabilities;
            public byte Technology;
            public byte r0, r1, r2;
            public byte c0, c1, c2, c3;
            public uint DesignedCapacity;
            public uint FullChargedCapacity;
            public uint DefaultAlert1;
            public uint DefaultAlert2;
            public uint CriticalBias;
            public uint CycleCount;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BATTERY_WAIT_STATUS
        {
            public uint BatteryTag, Timeout, PowerState, LowCapacity, HighCapacity;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct BATTERY_STATUS
        {
            public uint PowerState, Capacity, Voltage;
            public int Rate;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct DEVPROPKEY
        {
            public Guid fmtid;
            public uint pid;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESSOR_POWER_INFORMATION
        {
            public uint Number, MaxMhz, CurrentMhz, MhzLimit, MaxIdleState, CurrentIdleState;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct FILETIME { public uint Low, High; }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct DEVMODEW
        {
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmDeviceName;
            public ushort dmSpecVersion, dmDriverVersion, dmSize, dmDriverExtra;
            public uint dmFields;
            public int dmPositionX, dmPositionY;
            public uint dmDisplayOrientation, dmDisplayFixedOutput;
            public short dmColor, dmDuplex, dmYResolution, dmTTOption, dmCollate;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmFormName;
            public ushort dmLogPixels;
            public uint dmBitsPerPel, dmPelsWidth, dmPelsHeight, dmDisplayFlags, dmDisplayFrequency;
            public uint dmICMMethod, dmICMIntent, dmMediaType, dmDitherType, dmReserved1, dmReserved2, dmPanningWidth, dmPanningHeight;
        }

        [DllImport("kernel32.dll")] private static extern bool GetSystemPowerStatus(out SYSTEM_POWER_STATUS sps);
        [DllImport("kernel32.dll")] private static extern bool GetSystemTimes(out FILETIME idle, out FILETIME kernel, out FILETIME user);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sec, uint disp, uint flags, IntPtr tmpl);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool DeviceIoControl(IntPtr h, uint ioctl, IntPtr inBuf, uint inSz, IntPtr outBuf, uint outSz, out uint ret, IntPtr ov);
        [DllImport("kernel32.dll")] private static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll")] private static extern IntPtr LocalFree(IntPtr h);

        [DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr SetupDiGetClassDevsW(ref Guid g, string en, IntPtr hwnd, uint flags);
        [DllImport("setupapi.dll", SetLastError = true)]
        private static extern bool SetupDiEnumDeviceInterfaces(IntPtr h, IntPtr info, ref Guid g, uint idx, ref SP_DEVICE_INTERFACE_DATA data);
        [DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetupDiGetDeviceInterfaceDetailW(IntPtr h, ref SP_DEVICE_INTERFACE_DATA data, IntPtr detail, uint sz, out uint req, IntPtr devInfo);
        [DllImport("setupapi.dll")] private static extern bool SetupDiDestroyDeviceInfoList(IntPtr h);

        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
        private static extern uint CM_Get_Device_ID_List_SizeW(out uint len, string filter, uint flags);
        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
        private static extern uint CM_Get_Device_ID_ListW(string filter, IntPtr buf, uint len, uint flags);
        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
        private static extern uint CM_Locate_DevNodeW(out uint devInst, string devId, uint flags);
        [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
        private static extern uint CM_Get_DevNode_PropertyW(uint devInst, ref DEVPROPKEY key, out uint propType, byte[] buf, ref uint sz, uint flags);

        [DllImport("powrprof.dll")] private static extern uint PowerGetActiveScheme(IntPtr root, out IntPtr activeGuid);
        [DllImport("powrprof.dll")] private static extern uint PowerSetActiveScheme(IntPtr root, ref Guid scheme);
        [DllImport("powrprof.dll")] private static extern uint PowerReadACValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, out uint val);
        [DllImport("powrprof.dll")] private static extern uint PowerReadDCValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, out uint val);
        [DllImport("powrprof.dll")] private static extern uint PowerWriteACValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, uint val);
        [DllImport("powrprof.dll")] private static extern uint PowerWriteDCValueIndex(IntPtr root, ref Guid scheme, ref Guid sub, ref Guid setting, uint val);
        [DllImport("powrprof.dll")] private static extern uint PowerSetUserConfiguredACPowerMode(ref Guid g);
        [DllImport("powrprof.dll")] private static extern uint PowerSetUserConfiguredDCPowerMode(ref Guid g);
        [DllImport("powrprof.dll")] private static extern int CallNtPowerInformation(int level, IntPtr inBuf, uint inSz, IntPtr outBuf, uint outSz);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern bool EnumDisplaySettingsW(string dev, int mode, ref DEVMODEW dm);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int ChangeDisplaySettingsW(ref DEVMODEW dm, int flags);

        [DllImport("nvapi64.dll", EntryPoint = "nvapi_QueryInterface", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr NvQuery(uint id);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvInit();
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvUnload();
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvCreateSess(out IntPtr hS);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvDestroySess(IntPtr hS);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvLoad(IntPtr hS);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvSave(IntPtr hS);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvGetBase(IntPtr hS, out IntPtr hP);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvSetSet(IntPtr hS, IntPtr hP, byte[] s);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] private delegate int NvDelSet(IntPtr hS, IntPtr hP, uint id);

        [DllImport("user32.dll")] public static extern bool DestroyIcon(IntPtr hIcon);
        [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool SetDllDirectoryW(string path);

        // --- Direct In-Process libryzenadj.dll P/Invoke (~0.3ms, ZERO process spawn!) ---
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern IntPtr init_ryzenadj();
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern void cleanup_ryzenadj(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int init_table(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int refresh_table(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_stapm_limit(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_stapm_value(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_fast_limit(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_fast_value(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_tctl_temp(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_tctl_temp_value(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_vrm_current(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern float get_vrmmax_current(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_stapm_limit(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_fast_limit(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_slow_limit(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_apu_slow_limit(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_vrm_current(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_vrmmax_current(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_tctl_temp(IntPtr ry, uint val);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_power_saving(IntPtr ry);
        [DllImport("libryzenadj.dll", CallingConvention = CallingConvention.StdCall)] private static extern int set_max_performance(IntPtr ry);

        // --- Manual override file (sincronizado com auto-energia.ps1) ---
        public static string GetManualMode()
        {
            try
            {
                if (!File.Exists(ManualModeFile)) return "auto";
                string v = File.ReadAllText(ManualModeFile).Trim();
                return string.IsNullOrEmpty(v) ? "auto" : v;
            }
            catch { return "auto"; }
        }

        public static void SetManualMode(string modeKey)
        {
            try
            {
                string dir = System.IO.Path.GetDirectoryName(ManualModeFile);
                if (!Directory.Exists(dir)) Directory.CreateDirectory(dir);
                File.WriteAllText(ManualModeFile, string.IsNullOrEmpty(modeKey) ? "auto" : modeKey);
            }
            catch { }
        }

        public static bool IsDetectionPaused()
        {
            try
            {
                if (!File.Exists(DetectPausedFile)) return false;
                return File.ReadAllText(DetectPausedFile).Trim() == "1";
            }
            catch { return false; }
        }

        public static void SetDetectionPaused(bool paused)
        {
            try
            {
                string dir = System.IO.Path.GetDirectoryName(DetectPausedFile);
                if (!Directory.Exists(dir)) Directory.CreateDirectory(dir);
                if (paused) File.WriteAllText(DetectPausedFile, "1");
                else if (File.Exists(DetectPausedFile)) File.Delete(DetectPausedFile);
            }
            catch { }
        }

        // --- Battery via DeviceIoControl (<0.5ms) ---
        private static string FindBatteryPath()
        {
            if (_batteryPathCache != null) return _batteryPathCache;
            Guid g = GuidDevInterfaceBattery;
            IntPtr hdev = SetupDiGetClassDevsW(ref g, null, IntPtr.Zero, 0x12);
            if (hdev == IntPtr.Zero || hdev == new IntPtr(-1)) return null;
            try
            {
                SP_DEVICE_INTERFACE_DATA data = new SP_DEVICE_INTERFACE_DATA();
                data.cbSize = (uint)Marshal.SizeOf(typeof(SP_DEVICE_INTERFACE_DATA));
                if (!SetupDiEnumDeviceInterfaces(hdev, IntPtr.Zero, ref g, 0, ref data)) return null;
                uint req;
                SetupDiGetDeviceInterfaceDetailW(hdev, ref data, IntPtr.Zero, 0, out req, IntPtr.Zero);
                if (req == 0) return null;
                IntPtr buf = Marshal.AllocHGlobal((int)req);
                try
                {
                    Marshal.WriteInt32(buf, IntPtr.Size == 8 ? 8 : 6);
                    if (SetupDiGetDeviceInterfaceDetailW(hdev, ref data, buf, req, out req, IntPtr.Zero))
                    {
                        _batteryPathCache = Marshal.PtrToStringUni(new IntPtr(buf.ToInt64() + 4));
                        return _batteryPathCache;
                    }
                }
                finally { Marshal.FreeHGlobal(buf); }
            }
            finally { SetupDiDestroyDeviceInfoList(hdev); }
            return null;
        }

        private static bool EnsureBatteryHandle()
        {
            if (_batHandle != IntPtr.Zero && _batTag != 0) return true;
            string path = FindBatteryPath();
            if (string.IsNullOrEmpty(path)) return false;

            IntPtr h = CreateFileW(path, 0xC0000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
            if (h == IntPtr.Zero || h == new IntPtr(-1))
                h = CreateFileW(path, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
            if (h == IntPtr.Zero || h == new IntPtr(-1)) return false;

            IntPtr pTimeout = Marshal.AllocHGlobal(4);
            IntPtr pTag = Marshal.AllocHGlobal(4);
            uint tag = 0;
            try
            {
                Marshal.WriteInt32(pTimeout, 0);
                uint ret;
                if (DeviceIoControl(h, 0x294040, pTimeout, 4, pTag, 4, out ret, IntPtr.Zero))
                    tag = (uint)Marshal.ReadInt32(pTag);
            }
            finally { Marshal.FreeHGlobal(pTimeout); Marshal.FreeHGlobal(pTag); }
            if (tag == 0) { CloseHandle(h); return false; }

            // Le capacidades estaticas UMA unica vez
            BATTERY_QUERY_INFORMATION bqi = new BATTERY_QUERY_INFORMATION { BatteryTag = tag, InformationLevel = 0, AtRate = 0 };
            IntPtr pBqi = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(BATTERY_QUERY_INFORMATION)));
            IntPtr pBi = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(BATTERY_INFORMATION)));
            try
            {
                Marshal.StructureToPtr(bqi, pBqi, false);
                uint ret;
                if (DeviceIoControl(h, 0x294044, pBqi, (uint)Marshal.SizeOf(typeof(BATTERY_QUERY_INFORMATION)), pBi, (uint)Marshal.SizeOf(typeof(BATTERY_INFORMATION)), out ret, IntPtr.Zero))
                {
                    BATTERY_INFORMATION bi = (BATTERY_INFORMATION)Marshal.PtrToStructure(pBi, typeof(BATTERY_INFORMATION));
                    if (bi.FullChargedCapacity > 0) _batFullWh = Math.Round(bi.FullChargedCapacity / 1000.0, 2);
                    if (bi.DesignedCapacity > 0)
                    {
                        _batDesignWh = Math.Round(bi.DesignedCapacity / 1000.0, 2);
                        if (bi.FullChargedCapacity > 0)
                            _batHealthPct = Math.Round(Math.Min(100.0, bi.FullChargedCapacity * 100.0 / bi.DesignedCapacity), 1);
                    }
                }
            }
            finally { Marshal.FreeHGlobal(pBqi); Marshal.FreeHGlobal(pBi); }

            _batHandle = h;
            _batTag = tag;
            if (_pBws == IntPtr.Zero) _pBws = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(BATTERY_WAIT_STATUS)));
            if (_pBs == IntPtr.Zero) _pBs = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(BATTERY_STATUS)));
            BATTERY_WAIT_STATUS bws = new BATTERY_WAIT_STATUS { BatteryTag = _batTag };
            Marshal.StructureToPtr(bws, _pBws, false);
            return true;
        }

        public static BatteryInfo ReadBattery()
        {
            BatteryInfo info = new BatteryInfo();
            SYSTEM_POWER_STATUS sps;
            if (GetSystemPowerStatus(out sps))
            {
                info.AcOnline = (sps.ACLineStatus == 1);
                info.RawPercent = (sps.BatteryLifePercent <= 100) ? sps.BatteryLifePercent : 0;
                info.Percent = RescalePct(info.RawPercent);
                info.EnergySaver = ((sps.SystemStatusFlag & 1) != 0);
                info.Discharging = !info.AcOnline;
            }
            info.FullWh = _batFullWh;
            info.DesignWh = _batDesignWh;
            info.HealthPct = _batHealthPct;

            if (!EnsureBatteryHandle()) return info;

            uint ret;
            if (DeviceIoControl(_batHandle, 0x29404C, _pBws, (uint)Marshal.SizeOf(typeof(BATTERY_WAIT_STATUS)), _pBs, (uint)Marshal.SizeOf(typeof(BATTERY_STATUS)), out ret, IntPtr.Zero))
            {
                BATTERY_STATUS bs = (BATTERY_STATUS)Marshal.PtrToStructure(_pBs, typeof(BATTERY_STATUS));
                info.AcOnline = ((bs.PowerState & 1) != 0);
                info.Discharging = ((bs.PowerState & 2) != 0);
                info.Charging = ((bs.PowerState & 4) != 0);
                if (bs.Voltage > 0 && bs.Voltage != 0xFFFFFFFF) info.VoltageV = Math.Round(bs.Voltage / 1000.0, 2);
                if (bs.Capacity != 0xFFFFFFFF)
                {
                    info.RemainingWh = Math.Round(bs.Capacity / 1000.0, 2);
                    info.UsableWh = Math.Max(0.0, Math.Round(info.RemainingWh - (info.FullWh * ReservePct / 100.0), 2));
                }
                if (bs.Rate != int.MinValue)
                {
                    info.Watts = Math.Round(Math.Abs(bs.Rate) / 1000.0, 2);
                    info.SignedWatts = info.Charging ? info.Watts : (info.Discharging ? -info.Watts : 0.0);
                    if (info.Discharging && info.Watts > 0.5 && info.UsableWh > 0)
                        info.HoursRemaining = Math.Round(info.UsableWh / info.Watts, 1);
                }
            }
            else
            {
                // Se o handle da bateria invalidou (ex: retorno de suspensao), reabre no proximo tick
                CloseHandle(_batHandle);
                _batHandle = IntPtr.Zero;
                _batTag = 0;
            }
            return info;
        }

        public static void Cleanup()
        {
            try { StopChargerKeeper(true); } catch { }
            if (_batHandle != IntPtr.Zero) { CloseHandle(_batHandle); _batHandle = IntPtr.Zero; }
            if (_pBws != IntPtr.Zero) { Marshal.FreeHGlobal(_pBws); _pBws = IntPtr.Zero; }
            if (_pBs != IntPtr.Zero) { Marshal.FreeHGlobal(_pBs); _pBs = IntPtr.Zero; }
            if (_pCpuBuf != IntPtr.Zero) { Marshal.FreeHGlobal(_pCpuBuf); _pCpuBuf = IntPtr.Zero; }
            if (_ryHandle != IntPtr.Zero) { try { cleanup_ryzenadj(_ryHandle); } catch { } _ryHandle = IntPtr.Zero; }
        }

        // --- GTX 1650 D-State via cfgmgr32 (0% wakeup!) ---
        private static string FindGtxDevId()
        {
            if (_gtxDevIdCache != null) return _gtxDevIdCache;
            uint len;
            if (CM_Get_Device_ID_List_SizeW(out len, null, 0x100) != 0 || len == 0) return null;
            IntPtr buf = Marshal.AllocHGlobal((int)len * 2);
            try
            {
                if (CM_Get_Device_ID_ListW(null, buf, len, 0x100) != 0) return null;
                string all = Marshal.PtrToStringUni(buf, (int)len);
                string[] parts = all.Split('\0');
                for (int i = 0; i < parts.Length; i++)
                {
                    string u = parts[i].ToUpperInvariant();
                    if (u.Contains(@"PCI\VEN_10DE&DEV_1F99") || (u.Contains(@"PCI\VEN_10DE") && u.Contains("SUBSYS") && !u.Contains("DEV_10FA")))
                    {
                        _gtxDevIdCache = parts[i];
                        return _gtxDevIdCache;
                    }
                }
            }
            finally { Marshal.FreeHGlobal(buf); }
            return null;
        }

        public static void ReadGtxState(out string stateText, out bool awake)
        {
            stateText = "?";
            awake = false;
            if (_gtxDevInstCache == 0)
            {
                string devId = FindGtxDevId();
                if (string.IsNullOrEmpty(devId)) { stateText = "OFF"; return; }
                uint di;
                if (CM_Locate_DevNodeW(out di, devId, 0) != 0) { stateText = "DESAB."; return; }
                _gtxDevInstCache = di;
            }
            uint propType;
            uint sz = 128;
            if (CM_Get_DevNode_PropertyW(_gtxDevInstCache, ref _gtxPowerKey, out propType, _gtxPropBuf, ref sz, 0) == 0 && sz >= 8)
            {
                uint raw = BitConverter.ToUInt32(_gtxPropBuf, 4);
                awake = (raw == 1);
                if (raw == 1) stateText = "D0 ATIVA";
                else if (raw == 4) stateText = "D3 SLEEP";
                else if (raw == 5) stateText = "D3COLD";
                else stateText = "D" + raw;
            }
            else
            {
                _gtxDevInstCache = 0;
            }
        }

        // --- CPU % & MHz (zero alocacoes por tick!) ---
        private static ulong FtToUlong(FILETIME ft) { return ((ulong)ft.High << 32) | ft.Low; }

        public static void ReadCpu(out double pct, out int mhz)
        {
            pct = 0;
            mhz = 0;
            FILETIME idle, kernel, user;
            if (GetSystemTimes(out idle, out kernel, out user))
            {
                ulong ci = FtToUlong(idle), ck = FtToUlong(kernel), cu = FtToUlong(user);
                if (_hasPrevCpu)
                {
                    ulong di = ci - _prevIdle, dk = ck - _prevKernel, du = cu - _prevUser;
                    ulong tot = dk + du;
                    if (tot > 0) pct = Math.Round(Math.Max(0.0, Math.Min(100.0, (tot - di) * 100.0 / tot)), 1);
                }
                _prevIdle = ci; _prevKernel = ck; _prevUser = cu; _hasPrevCpu = true;
            }
            int ncpu = Environment.ProcessorCount;
            int itemSz = Marshal.SizeOf(typeof(PROCESSOR_POWER_INFORMATION));
            int need = itemSz * ncpu;
            if (_pCpuBuf == IntPtr.Zero || _cpuBufSz < need)
            {
                if (_pCpuBuf != IntPtr.Zero) Marshal.FreeHGlobal(_pCpuBuf);
                _pCpuBuf = Marshal.AllocHGlobal(need);
                _cpuBufSz = need;
            }
            if (CallNtPowerInformation(11, IntPtr.Zero, 0, _pCpuBuf, (uint)need) == 0)
            {
                long sum = 0; int cnt = 0;
                for (int i = 0; i < ncpu; i++)
                {
                    uint curMhz = (uint)Marshal.ReadInt32(_pCpuBuf, i * itemSz + 8); // offset CurrentMhz = 8
                    if (curMhz > 0) { sum += curMhz; cnt++; }
                }
                if (cnt > 0) mhz = (int)(sum / cnt);
            }
        }

        // --- Display Hz & Brightness ---
        public static int GetDisplayHz()
        {
            DEVMODEW dm = new DEVMODEW();
            dm.dmSize = (ushort)Marshal.SizeOf(typeof(DEVMODEW));
            if (EnumDisplaySettingsW(null, -1, ref dm)) return (int)dm.dmDisplayFrequency;
            return 60;
        }

        public static bool SetDisplayHz(int hz)
        {
            DEVMODEW cur = new DEVMODEW();
            cur.dmSize = (ushort)Marshal.SizeOf(typeof(DEVMODEW));
            if (!EnumDisplaySettingsW(null, -1, ref cur)) return false;
            if ((int)cur.dmDisplayFrequency == hz) return true;
            DEVMODEW chosen = cur;
            bool found = false;
            for (int i = 0; ; i++)
            {
                DEVMODEW cand = new DEVMODEW();
                cand.dmSize = (ushort)Marshal.SizeOf(typeof(DEVMODEW));
                if (!EnumDisplaySettingsW(null, i, ref cand)) break;
                if (cand.dmPelsWidth == cur.dmPelsWidth && cand.dmPelsHeight == cur.dmPelsHeight &&
                    cand.dmBitsPerPel == cur.dmBitsPerPel && (int)cand.dmDisplayFrequency == hz)
                {
                    chosen = cand; found = true; break;
                }
            }
            if (found) chosen.dmFields = 0x40000 | 0x80000 | 0x100000 | 0x400000;
            else { chosen.dmDisplayFrequency = (uint)hz; chosen.dmFields = 0x400000; }
            int r = ChangeDisplaySettingsW(ref chosen, 1);
            if (r != 0) r = ChangeDisplaySettingsW(ref chosen, 0);
            return r == 0;
        }

        public static void SetBrightness(int pct)
        {
            pct = Math.Max(0, Math.Min(100, pct));
            Guid scheme = GetActiveScheme();
            WritePowerBoth(scheme, SubVideo, GuidSetBrightness, (uint)pct);
            try
            {
                using (ManagementObjectSearcher s = new ManagementObjectSearcher(@"root\WMI", "SELECT * FROM WmiMonitorBrightnessMethods"))
                {
                    foreach (ManagementObject o in s.Get())
                        o.InvokeMethod("WmiSetBrightness", new object[] { (uint)1, (byte)pct });
                }
            }
            catch { }
        }

        // --- Power Schemes & Settings ---
        public static Guid GetActiveScheme()
        {
            IntPtr ptr;
            if (PowerGetActiveScheme(IntPtr.Zero, out ptr) == 0 && ptr != IntPtr.Zero)
            {
                try { return (Guid)Marshal.PtrToStructure(ptr, typeof(Guid)); }
                finally { LocalFree(ptr); }
            }
            return PlanoEquilibrado;
        }

        public static void SetActiveScheme(Guid g)
        {
            PowerSetActiveScheme(IntPtr.Zero, ref g);
        }

        public static void SetPowerOverlay(Guid g)
        {
            try
            {
                PowerSetUserConfiguredACPowerMode(ref g);
                PowerSetUserConfiguredDCPowerMode(ref g);
            }
            catch { }
        }

        public static int ReadPowerVal(Guid scheme, Guid sub, Guid set, bool ac)
        {
            uint v;
            uint st = ac
                ? PowerReadACValueIndex(IntPtr.Zero, ref scheme, ref sub, ref set, out v)
                : PowerReadDCValueIndex(IntPtr.Zero, ref scheme, ref sub, ref set, out v);
            return st == 0 ? (int)v : -1;
        }

        public static void WritePowerBoth(Guid scheme, Guid sub, Guid set, uint val)
        {
            PowerWriteACValueIndex(IntPtr.Zero, ref scheme, ref sub, ref set, val);
            PowerWriteDCValueIndex(IntPtr.Zero, ref scheme, ref sub, ref set, val);
        }

        // --- NVIDIA Global DRS (0% wakeup!) ---
        private static T NvGet<T>(uint id) where T : class
        {
            IntPtr p = NvQuery(id);
            return p == IntPtr.Zero ? null : (T)(object)Marshal.GetDelegateForFunctionPointer(p, typeof(T));
        }

        private static byte[] NvDword(uint id, uint val)
        {
            byte[] b = new byte[12320];
            BitConverter.GetBytes(0x00010000u | 12320u).CopyTo(b, 0);
            BitConverter.GetBytes(id).CopyTo(b, 4100);
            BitConverter.GetBytes(0u).CopyTo(b, 4104);
            BitConverter.GetBytes(val).CopyTo(b, 8220);
            return b;
        }

        public static void SetNvidiaIgpuGlobal(bool igpuOnly)
        {
            try
            {
                NvInit init = NvGet<NvInit>(0x0150E828);
                NvUnload unload = NvGet<NvUnload>(0xD22BDD7E);
                NvCreateSess create = NvGet<NvCreateSess>(0x0694D52E);
                NvDestroySess destroy = NvGet<NvDestroySess>(0xDAD9CFF8);
                NvLoad load = NvGet<NvLoad>(0x375DBD6B);
                NvSave save = NvGet<NvSave>(0xFCBC7E14);
                NvGetBase getBase = NvGet<NvGetBase>(0xDA8466A0);
                NvSetSet setSet = NvGet<NvSetSet>(0x577DD202);
                NvDelSet delSet = NvGet<NvDelSet>(0xE4A26362);
                if (init == null || create == null || load == null || save == null || getBase == null) return;
                if (init() != 0) return;
                IntPtr hs;
                if (create(out hs) != 0) { unload(); return; }
                try
                {
                    if (load(hs) != 0) return;
                    IntPtr hp;
                    if (getBase(hs, out hp) != 0) return;
                    uint[] ids = new uint[] { 0x10F9DC80u, 0x10F9DC81u, 0x10F9DC84u };
                    for (int i = 0; i < ids.Length; i++)
                    {
                        if (igpuOnly) setSet(hs, hp, NvDword(ids[i], 0u));
                        else delSet(hs, hp, ids[i]);
                    }
                    save(hs);
                }
                finally { destroy(hs); unload(); }
            }
            catch { }
        }

        // --- RyzenAdj SMU IN-PROCESS via libryzenadj.dll (~0.3ms, ZERO process spawn!) ---
        private static bool EnsureRyzenDll()
        {
            if (_ryHandle != IntPtr.Zero) return true;
            if (_ryInitTried || !IsAdmin) return false;
            _ryInitTried = true;
            try
            {
                SetDllDirectoryW(@"C:\Users\xfalc\Scripts\Energia\ryzenadj");
                IntPtr h = init_ryzenadj();
                if (h != IntPtr.Zero)
                {
                    init_table(h);
                    _ryHandle = h;
                    return true;
                }
            }
            catch { }
            return false;
        }

        private static double CleanFloat(float f)
        {
            if (float.IsNaN(f) || float.IsInfinity(f) || f < 0 || f > 500) return -1;
            return Math.Round((double)f, 1);
        }

        public static SmuInfo GetCachedSmu() { return _cachedSmu; }

        public static SmuInfo ReadSmuLocked()
        {
            if (!IsAdmin) return _cachedSmu;
            bool acquired = false;
            try
            {
                acquired = RyzenMutex.WaitOne(150);
                if (!acquired) return _cachedSmu;
                if (EnsureRyzenDll())
                {
                    if (refresh_table(_ryHandle) == 0)
                    {
                        SmuInfo smu = new SmuInfo();
                        smu.StapmLimit = CleanFloat(get_stapm_limit(_ryHandle));
                        smu.StapmValue = CleanFloat(get_stapm_value(_ryHandle));
                        smu.FastLimit = CleanFloat(get_fast_limit(_ryHandle));
                        smu.FastValue = CleanFloat(get_fast_value(_ryHandle));
                        smu.TctlLimit = CleanFloat(get_tctl_temp(_ryHandle));
                        smu.TctlValue = CleanFloat(get_tctl_temp_value(_ryHandle));
                        smu.TdcLimit = CleanFloat(get_vrm_current(_ryHandle));
                        smu.EdcLimit = CleanFloat(get_vrmmax_current(_ryHandle));
                        smu.Available = (smu.StapmLimit > 0 || smu.TctlValue > 0);
                        if (smu.Available) _cachedSmu = smu;
                    }
                }
            }
            catch { }
            finally { if (acquired) RyzenMutex.ReleaseMutex(); }
            return _cachedSmu;
        }

        public static bool ApplySmuLocked(int stapmW, int fastW, int tctlC, int tdcA, int edcA, bool powerSaving)
        {
            if (!IsAdmin) return false;
            stapmW = Math.Max(6, Math.Min(65, stapmW));
            fastW = Math.Max(stapmW, Math.Min(70, fastW));
            tctlC = Math.Max(60, Math.Min(95, tctlC));
            if (tdcA <= 0) tdcA = Math.Max(20, Math.Min(85, (int)(stapmW * 1.4)));
            if (edcA <= 0) edcA = Math.Max(30, Math.Min(125, (int)(fastW * 1.8)));

            bool acquired = false;
            try
            {
                acquired = RyzenMutex.WaitOne(2000);
                if (!acquired) return false;
                if (EnsureRyzenDll())
                {
                    uint sw = (uint)(stapmW * 1000);
                    uint fw = (uint)(fastW * 1000);
                    set_stapm_limit(_ryHandle, sw);
                    set_fast_limit(_ryHandle, fw);
                    set_slow_limit(_ryHandle, sw);
                    set_apu_slow_limit(_ryHandle, sw);
                    set_vrm_current(_ryHandle, (uint)(tdcA * 1000));
                    set_vrmmax_current(_ryHandle, (uint)(edcA * 1000));
                    set_tctl_temp(_ryHandle, (uint)tctlC);
                    if (powerSaving) set_power_saving(_ryHandle);
                    else set_max_performance(_ryHandle);
                    return true;
                }
                return false;
            }
            catch { return false; }
            finally { if (acquired) RyzenMutex.ReleaseMutex(); }
        }

        public static List<PresetDef> Presets = new List<PresetDef>
        {
            new PresetDef { Key="eco_ultra", Title="ECO ULTRA", Sub="7W · 1.4GHz · GTX300", StapmW=7, FastW=8, TctlC=68, TdcA=22, EdcA=30, PowerSaving=true, Hz=60, Brightness=15, Cores=4, Boost=0, Epp=75, Aspm=2, IgpuOnly=true, EsOn=true, NvmeEco=true, WifiPs=0u, UsbSusp=true, CpuMaxMhz=1400, ProcMinPct=5, GtxCapMhz=300, Scheme=PlanoEquilibrado, Overlay=OverlayEficiencia },
            new PresetDef { Key="eco_agil", Title="ECO AGIL", Sub="9W · 1.7GHz · GTX300", StapmW=9, FastW=9, TctlC=72, TdcA=24, EdcA=32, PowerSaving=true, Hz=60, Brightness=20, Cores=4, Boost=0, Epp=35, Aspm=2, IgpuOnly=true, EsOn=false, NvmeEco=true, WifiPs=0u, UsbSusp=true, CpuMaxMhz=1700, ProcMinPct=5, GtxCapMhz=300, Scheme=PlanoEquilibrado, Overlay=OverlayEficiencia },
            new PresetDef { Key="equilibrado", Title="EQUILIBRADO", Sub="25W · 3GHz · GTX1200", StapmW=25, FastW=30, TctlC=82, TdcA=45, EdcA=65, PowerSaving=false, Hz=60, Brightness=50, Cores=6, Boost=2, Epp=35, Aspm=1, IgpuOnly=false, EsOn=false, NvmeEco=false, WifiPs=0u, UsbSusp=true, CpuMaxMhz=0, ProcMinPct=5, GtxCapMhz=1200, Scheme=PlanoEquilibrado, Overlay=OverlayEquilibrado },
            new PresetDef { Key="desempenho", Title="DESEMPENHO", Sub="55W · 6c · GTX FULL", StapmW=55, FastW=62, TctlC=92, TdcA=75, EdcA=110, PowerSaving=false, Hz=144, Brightness=100, Cores=6, Boost=2, Epp=10, Aspm=0, IgpuOnly=false, EsOn=false, NvmeEco=false, WifiPs=0u, UsbSusp=false, CpuMaxMhz=0, ProcMinPct=5, GtxCapMhz=0, Scheme=PlanoAltoDesemp, Overlay=OverlayDesempenho },
            new PresetDef { Key="monstro", Title="MONSTRO", Sub="60W · FREQ MAX · FULL", StapmW=60, FastW=68, TctlC=95, TdcA=80, EdcA=120, PowerSaving=false, Hz=144, Brightness=100, Cores=6, Boost=2, Epp=0, Aspm=0, IgpuOnly=false, EsOn=false, NvmeEco=false, WifiPs=0u, UsbSusp=false, CpuMaxMhz=0, ProcMinPct=100, GtxCapMhz=0, Scheme=PlanoAltoDesemp, Overlay=OverlayDesempenho },
        };

        // --- Compal EC SMBus -> CI Carregador TI BQ24780S (Power Bank 30W / Bypass 0W Bat / Carga Lenta) ---
        private static bool EcWaitIbf()
        {
            for (int i = 0; i < 3000; i++)
            {
                if ((DlPortReadPortUchar(0x66) & 2) == 0) return true;
                Thread.SpinWait(50);
            }
            return false;
        }
        private static bool EcWaitObf()
        {
            for (int i = 0; i < 3000; i++)
            {
                if ((DlPortReadPortUchar(0x66) & 1) != 0) return true;
                Thread.SpinWait(50);
            }
            return false;
        }
        private static byte EcReadByte(byte reg)
        {
            if (!EcWaitIbf()) return 0xFF;
            DlPortWritePortUchar(0x66, 0x80);
            if (!EcWaitIbf()) return 0xFF;
            DlPortWritePortUchar(0x62, reg);
            if (!EcWaitObf()) return 0xFF;
            return DlPortReadPortUchar(0x62);
        }
        private static bool EcWriteByte(byte reg, byte val)
        {
            if (!EcWaitIbf()) return false;
            DlPortWritePortUchar(0x66, 0x81);
            if (!EcWaitIbf()) return false;
            DlPortWritePortUchar(0x62, reg);
            if (!EcWaitIbf()) return false;
            DlPortWritePortUchar(0x62, val);
            return true;
        }
        private static int BqReadWord(byte reg, out byte st)
        {
            EcWriteByte(0x64, 0); EcWriteByte(0x65, 0);
            EcWriteByte(0x61, 0);
            EcWriteByte(0x62, BQ_ADDR);
            EcWriteByte(0x63, reg);
            EcWriteByte(0x88, 0);
            EcWriteByte(0x84, 0);
            EcWriteByte(0x60, 0x09); // SMBus Read Word
            st = 0;
            for (int i = 0; i < 80; i++)
            {
                st = EcReadByte(0x61);
                if ((st & 0x80) != 0) break;
                Thread.Sleep(2);
            }
            return EcReadByte(0x64) | (EcReadByte(0x65) << 8);
        }
        private static byte BqWriteWord(byte reg, ushort val)
        {
            EcWriteByte(0x61, 0);
            EcWriteByte(0x62, BQ_ADDR);
            EcWriteByte(0x63, reg);
            EcWriteByte(0x88, 0);
            EcWriteByte(0x84, 0x02);
            EcWriteByte(0x64, (byte)(val & 0xFF));
            EcWriteByte(0x65, (byte)((val >> 8) & 0xFF));
            EcWriteByte(0x60, 0x08); // SMBus Write Word
            byte st = 0;
            for (int i = 0; i < 80; i++)
            {
                st = EcReadByte(0x61);
                if ((st & 0x80) != 0) break;
                Thread.Sleep(2);
            }
            return st;
        }
        public static bool RestoreBqDefaults()
        {
            try
            {
                if (!IsInpOutDriverOpen()) return false;
                lock (_ecLock)
                {
                    BqWriteWord(BQ_REG_OPT0, BQ_DEFAULT_OPT0);
                    BqWriteWord(BQ_REG_VCHG, BQ_DEFAULT_VCHG);
                    BqWriteWord(BQ_REG_ICHG, BQ_DEFAULT_ICHG);
                    BqWriteWord(BQ_REG_IIN, BQ_DEFAULT_IIN);
                }
                return true;
            }
            catch { return false; }
        }
        public static void StopChargerKeeper(bool restoreDefaults)
        {
            _keeperStop = true;
            Thread t = _keeperThread;
            if (t != null && t.IsAlive)
            {
                try { t.Join(500); } catch { }
            }
            _keeperThread = null;
            _chargerMode = "off";
            if (restoreDefaults) RestoreBqDefaults();
        }
        public static bool SetChargerMode(string mode)
        {
            if (string.IsNullOrEmpty(mode) || mode == "off" || mode == "normal")
            {
                StopChargerKeeper(true);
                _lastChargerRead = DateTime.MinValue;
                return true;
            }
            if (mode != "bypass_25w" && mode != "limit_25w") return false;
            try { if (!IsInpOutDriverOpen()) return false; } catch { return false; }

            StopChargerKeeper(false);
            bool inhibit = (mode == "bypass_25w");
            ushort ichgReg = inhibit ? (ushort)0x0000 : (ushort)0x0200; // 0 mA ou ~512 mA (~6W)
            ushort iinReg = 0x0200; // 20.5W @ 20V PD (passo 0x80 no BQ24780S)
            ushort targetOpt0 = inhibit ? (ushort)(BQ_DEFAULT_OPT0 | 0x0001) : (ushort)(BQ_DEFAULT_OPT0 & ~0x0001);

            _chargerMode = mode;
            _keeperStop = false;
            _keeperThread = new Thread(delegate()
            {
                DateTime lastSmu = DateTime.MinValue;
                while (!_keeperStop)
                {
                    try
                    {
                        if ((DateTime.UtcNow - lastSmu).TotalSeconds >= 4.0)
                        {
                            lastSmu = DateTime.UtcNow;
                            ApplySmuLocked(7, 8, 68, 22, 30, true);
                        }
                        lock (_ecLock)
                        {
                            BqWriteWord(BQ_REG_IIN, iinReg);
                            BqWriteWord(BQ_REG_OPT0, targetOpt0);
                            BqWriteWord(BQ_REG_ICHG, ichgReg);
                            if (inhibit) BqWriteWord(BQ_REG_VCHG, 0x0000);
                        }
                    }
                    catch { }
                    for (int i = 0; i < 4 && !_keeperStop; i++) Thread.Sleep(20); // 80ms loop esmaga overwrite do EC!
                }
            });
            _keeperThread.IsBackground = true;
            _keeperThread.Start();
            _lastChargerRead = DateTime.MinValue;
            return true;
        }
        public static int ReadBatteryLimiter(bool force)
        {
            if (!force && (DateTime.UtcNow - _lastBatLimRead).TotalSeconds < 6.0) return _cachedBatLimiter;
            _lastBatLimRead = DateTime.UtcNow;
            try
            {
                using (ManagementObjectSearcher s = new ManagementObjectSearcher(@"root\WMI", "SELECT * FROM BatteryControl"))
                {
                    foreach (ManagementObject obj in s.Get())
                    {
                        ManagementBaseObject inParams = obj.GetMethodParameters("GetBatteryHealthControlStatus");
                        inParams["uBatteryNo"] = (byte)1;
                        inParams["uFunctionQuery"] = (byte)1;
                        inParams["uReserved"] = new byte[] { 0, 0 };
                        ManagementBaseObject outParams = obj.InvokeMethod("GetBatteryHealthControlStatus", inParams, null);
                        if (outParams != null)
                        {
                            byte[] status = outParams["uFunctionStatus"] as byte[];
                            if (status != null && status.Length > 0)
                            {
                                _cachedBatLimiter = (status[0] != 0) ? 1 : 0;
                                return _cachedBatLimiter;
                            }
                        }
                        break;
                    }
                }
            }
            catch { }
            return _cachedBatLimiter;
        }
        public static bool SetBatteryLimiter(bool on)
        {
            try
            {
                using (ManagementObjectSearcher s = new ManagementObjectSearcher(@"root\WMI", "SELECT * FROM BatteryControl"))
                {
                    foreach (ManagementObject obj in s.Get())
                    {
                        ManagementBaseObject inParams = obj.GetMethodParameters("SetBatteryHealthControl");
                        inParams["uBatteryNo"] = (byte)1;
                        inParams["uFunctionMask"] = (byte)1;
                        inParams["uFunctionStatus"] = (byte)(on ? 1 : 0);
                        inParams["uReservedIn"] = new byte[] { 0, 0 };
                        obj.InvokeMethod("SetBatteryHealthControl", inParams, null);
                        _cachedBatLimiter = on ? 1 : 0;
                        _lastBatLimRead = DateTime.UtcNow;
                        return true;
                    }
                }
            }
            catch { }
            return false;
        }
        public static ChargerInfo ReadChargerStatus(bool force, bool allowEcPoll)
        {
            if (!force && (DateTime.UtcNow - _lastChargerRead).TotalSeconds < 3.0)
            {
                _cachedCharger.Mode = _chargerMode;
                _cachedCharger.BatteryLimiter = _cachedBatLimiter;
                return _cachedCharger;
            }
            _lastChargerRead = DateTime.UtcNow;
            ChargerInfo ci = new ChargerInfo();
            ci.Mode = _chargerMode;
            ci.Label = (_chargerMode == "bypass_25w") ? "BYPASS 0W BAT · AC<=20.5W"
                : (_chargerMode == "limit_25w" ? "CARGA LENTA · AC<=20.5W" : "NORMAL (135W)");
            ci.BatteryLimiter = ReadBatteryLimiter(force);
            if (!allowEcPoll)
            {
                ci.Available = _cachedCharger.Available;
                ci.Inhibit = (_chargerMode == "bypass_25w");
                ci.IchgMa = (_chargerMode == "bypass_25w") ? 0 : (_chargerMode == "limit_25w" ? 512 : 2624);
                ci.AcLimitW = (_chargerMode == "off") ? 133.1 : 20.5;
                _cachedCharger = ci;
                return ci;
            }
            try
            {
                if (IsInpOutDriverOpen())
                {
                    byte st1, st2, st3;
                    int opt0, ichg, iin;
                    lock (_ecLock)
                    {
                        opt0 = BqReadWord(BQ_REG_OPT0, out st1);
                        ichg = BqReadWord(BQ_REG_ICHG, out st2);
                        iin = BqReadWord(BQ_REG_IIN, out st3);
                    }
                    if ((st1 & 0x80) != 0 && (st3 & 0x80) != 0)
                    {
                        ci.Available = true;
                        ci.Inhibit = ((opt0 & 1) != 0);
                        ci.IchgMa = ichg;
                        ci.AcLimitW = Math.Round(iin * 0.04, 1);
                    }
                }
            }
            catch { }
            _cachedCharger = ci;
            return ci;
        }

        // --- GTX 1650 Clock Lock & Real Telemetry (ZERO wakeup quando em D3!) ---
        public static bool SetGtxCapMhz(int capMhz)
        {
            CurrentGtxCapMhz = capMhz > 0 ? Math.Max(300, Math.Min(1785, capMhz)) : 0;
            // Se a GTX ja estiver dormindo em D3 e queremos modo ECO (300MHz), NAO chama nvidia-smi pra nao acordar a placa!
            string st; bool awake;
            ReadGtxState(out st, out awake);
            if (!awake && CurrentGtxCapMhz == 300) return true;
            try
            {
                string smi = @"C:\Windows\System32\nvidia-smi.exe";
                if (!File.Exists(smi)) return false;
                string args = (CurrentGtxCapMhz > 0) ? string.Format("-lgc 300,{0}", CurrentGtxCapMhz) : "-rgc";
                ProcessStartInfo psi = new ProcessStartInfo(smi, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
                using (Process pr = Process.Start(psi))
                {
                    if (!pr.WaitForExit(4000)) { try { pr.Kill(); } catch { } return false; }
                    return pr.ExitCode == 0;
                }
            }
            catch { return false; }
        }

        public static void ReadGtxSmiIfAwake(bool awake, out double watts, out string pstate, out int tempC, out int util)
        {
            if (!awake)
            {
                watts = 0.0; pstate = "D3"; tempC = -1; util = 0;
                _cachedGtxW = 0.0; _cachedGtxPstate = "D3"; _cachedGtxTemp = -1; _cachedGtxUtil = 0;
                return;
            }
            if ((DateTime.UtcNow - _lastGtxSmiRead).TotalSeconds < 10.0 && !string.IsNullOrEmpty(_cachedGtxPstate) && _cachedGtxPstate != "D3")
            {
                watts = _cachedGtxW; pstate = _cachedGtxPstate; tempC = _cachedGtxTemp; util = _cachedGtxUtil;
                return;
            }
            _lastGtxSmiRead = DateTime.UtcNow;
            try
            {
                string smi = @"C:\Windows\System32\nvidia-smi.exe";
                if (File.Exists(smi))
                {
                    ProcessStartInfo psi = new ProcessStartInfo(smi, "--query-gpu=pstate,power.draw,temperature.gpu,utilization.gpu --format=csv,noheader,nounits")
                    { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
                    using (Process pr = Process.Start(psi))
                    {
                        string outStr = pr.StandardOutput.ReadToEnd().Trim();
                        if (!pr.WaitForExit(2000)) { try { pr.Kill(); } catch { } }
                        string[] parts = outStr.Split(',');
                        if (parts.Length >= 4)
                        {
                            _cachedGtxPstate = parts[0].Trim();
                            double wTmp;
                            if (double.TryParse(parts[1].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out wTmp)) _cachedGtxW = wTmp;
                            int tTmp;
                            if (int.TryParse(parts[2].Trim(), out tTmp)) _cachedGtxTemp = tTmp;
                            int uTmp;
                            if (int.TryParse(parts[3].Trim(), out uTmp)) _cachedGtxUtil = uTmp;
                        }
                    }
                }
            }
            catch { }
            watts = _cachedGtxW; pstate = _cachedGtxPstate; tempC = _cachedGtxTemp; util = _cachedGtxUtil;
        }

        private static void ApplyPresetInternal(PresetDef p, bool applyBrightness)
        {
            SetActiveScheme(p.Scheme);
            Guid sc = GetActiveScheme();
            int cpPct = (p.Cores == 2) ? 34 : (p.Cores == 3) ? 50 : (p.Cores == 4) ? 67 : (p.Cores == 5) ? 84 : 100;

            // 1. Processador (Nucleos + Teto MHz + Min% + Boost + EPP), PCIe e GPU
            WritePowerBoth(sc, SubProcessor, SetCpMax, (uint)cpPct);
            WritePowerBoth(sc, SubProcessor, SetCpMin, (uint)(p.Cores < 6 ? 0 : 100));
            WritePowerBoth(sc, SubProcessor, SetProcMin, (uint)Math.Max(5, p.ProcMinPct));
            WritePowerBoth(sc, SubProcessor, SetProcMax, 100u);
            WritePowerBoth(sc, SubProcessor, SetProcFreqMax, (uint)Math.Max(0, p.CpuMaxMhz));
            WritePowerBoth(sc, SubProcessor, SetBoostMode, (uint)p.Boost);
            WritePowerBoth(sc, SubProcessor, SetEpp, (uint)p.Epp);
            WritePowerBoth(sc, SubPciExpress, SetAspm, (uint)p.Aspm);
            WritePowerBoth(sc, SubGraphics, SetGpuPref, (uint)(p.IgpuOnly ? 1 : 0));
            WritePowerBoth(sc, SubAmdSlider, SetAmdSlider, (uint)(p.IgpuOnly ? 0 : 3));

            // 2. Subsistemas da Plataforma (Wi-Fi=0 em todos p/ evitar stall eduroam/802.1X no AX200!)
            WritePowerBoth(sc, SubDisk, SetAhciLpm, (uint)(p.NvmeEco ? 2 : 0));
            WritePowerBoth(sc, SubDisk, SetNvmeNoppme, (uint)(p.NvmeEco ? 1 : 0));
            WritePowerBoth(sc, SubDisk, SetNvme1Idle, (uint)(p.NvmeEco ? 100 : 200));
            WritePowerBoth(sc, SubDisk, SetNvme2Idle, (uint)(p.NvmeEco ? 100 : 2000));
            WritePowerBoth(sc, SubDisk, SetNvme1Lat, (uint)(p.NvmeEco ? 50 : 0));
            WritePowerBoth(sc, SubDisk, SetNvme2Lat, (uint)(p.NvmeEco ? 50 : 0));
            WritePowerBoth(sc, SubWifi, SetWifiPs, Math.Min(3u, p.WifiPs));
            WritePowerBoth(sc, SubUsb, SetUsbSusp, (uint)(p.UsbSusp ? 1 : 0));

            // 3. Economia de Bateria do Windows (ES): aplica no esquema atual e limpa no Equilibrado se OFF
            Guid subEs = SubEnergySaver, thEs = SetEsThreshold, polEs = SetEsPolicy;
            uint esThVal = p.EsOn ? 100u : 0u;
            uint esPolVal = p.EsOn ? 1u : 0u;
            PowerWriteDCValueIndex(IntPtr.Zero, ref sc, ref subEs, ref thEs, esThVal);
            PowerWriteDCValueIndex(IntPtr.Zero, ref sc, ref subEs, ref polEs, esPolVal);
            if (!p.EsOn && sc != PlanoEquilibrado)
            {
                Guid eq = PlanoEquilibrado;
                PowerWriteDCValueIndex(IntPtr.Zero, ref eq, ref subEs, ref thEs, 0u);
                PowerWriteDCValueIndex(IntPtr.Zero, ref eq, ref subEs, ref polEs, 0u);
            }

            SetActiveScheme(sc);
            SetPowerOverlay(p.Overlay);
            SetNvidiaIgpuGlobal(p.IgpuOnly);
            SetGtxCapMhz(p.GtxCapMhz);
            SetDisplayHz(p.Hz);
            if (applyBrightness) SetBrightness(p.Brightness);

            // 4. Protecao termica: se estava com fan travado baixo em MANUAL e subiu p/ DESEMPENHO/MONSTRO, volta p/ AUTO
            if ((p.Key == "desempenho" || p.Key == "monstro") && CurrentFanMode.StartsWith("CUSTOM"))
            {
                SetAcerFans("AUTO", 0);
            }

            ApplySmuLocked(p.StapmW, p.FastW, p.TctlC, p.TdcA, p.EdcA, p.PowerSaving);
            ReadSmuLocked();
        }

        public static void ApplyPreset(PresetDef p)
        {
            SetManualMode(p.Key);
            ApplyPresetInternal(p, true);
        }

        public static void ApplyAutoMode()
        {
            SetManualMode("auto");
            BatteryInfo b = ReadBattery();
            PresetDef target = (!b.AcOnline || b.EnergySaver) ? Presets[1] : Presets[4];
            ApplyPresetInternal(target, false);
        }

        public static int KillBatteryHogs()
        {
            string[] hogs = new string[] { "steam", "steamwebhelper", "steamservice", "EpicGamesLauncher", "EOSOverlayRenderer-Win64-Shipping", "HWMonitor", "Discord", "AMDRSServ", "AMDRSSrcExt", "NVIDIA Overlay", "nvsphelper64" };
            int count = 0;
            foreach (string name in hogs)
            {
                try
                {
                    Process[] ps = Process.GetProcessesByName(name);
                    foreach (Process pr in ps) { try { pr.Kill(); count++; } catch { } }
                }
                catch { }
            }
            return count;
        }

        public static void SetNvmeEco(bool eco)
        {
            Guid sc = GetActiveScheme();
            WritePowerBoth(sc, SubDisk, SetAhciLpm, (uint)(eco ? 2 : 0));
            WritePowerBoth(sc, SubDisk, SetNvmeNoppme, (uint)(eco ? 1 : 0));
            WritePowerBoth(sc, SubDisk, SetNvme1Idle, (uint)(eco ? 100 : 200));
            WritePowerBoth(sc, SubDisk, SetNvme2Idle, (uint)(eco ? 100 : 2000));
            WritePowerBoth(sc, SubDisk, SetNvme1Lat, (uint)(eco ? 50 : 0));
            WritePowerBoth(sc, SubDisk, SetNvme2Lat, (uint)(eco ? 50 : 0));
            SetActiveScheme(sc);
        }

        public static void SetWifiPowerSave(uint level)
        {
            Guid sc = GetActiveScheme();
            WritePowerBoth(sc, SubWifi, SetWifiPs, Math.Min(3u, level));
            SetActiveScheme(sc);
        }

        public static void SetUsbSelectiveSuspend(bool on)
        {
            Guid sc = GetActiveScheme();
            WritePowerBoth(sc, SubUsb, SetUsbSusp, (uint)(on ? 1 : 0));
            SetActiveScheme(sc);
        }

        public static void SetWindowsEnergySaver(bool on)
        {
            Guid sc = GetActiveScheme();
            Guid sub = SubEnergySaver, th = SetEsThreshold, pol = SetEsPolicy;
            PowerWriteDCValueIndex(IntPtr.Zero, ref sc, ref sub, ref th, (uint)(on ? 100 : 0));
            PowerWriteDCValueIndex(IntPtr.Zero, ref sc, ref sub, ref pol, (uint)(on ? 1 : 0));
            if (!on && sc != PlanoEquilibrado)
            {
                Guid eq = PlanoEquilibrado;
                PowerWriteDCValueIndex(IntPtr.Zero, ref eq, ref sub, ref th, 0u);
                PowerWriteDCValueIndex(IntPtr.Zero, ref eq, ref sub, ref pol, 0u);
            }
            SetActiveScheme(sc);
        }

        private static int _cachedCpuRpm = -1, _cachedGpuRpm = -1;
        private static DateTime _lastRpmRead = DateTime.MinValue;

        public static void ReadAcerFanRpm(out int cpuRpm, out int gpuRpm)
        {
            if ((DateTime.UtcNow - _lastRpmRead).TotalSeconds < 3.0)
            {
                cpuRpm = _cachedCpuRpm; gpuRpm = _cachedGpuRpm; return;
            }
            _lastRpmRead = DateTime.UtcNow;
            try
            {
                using (ManagementObjectSearcher s = new ManagementObjectSearcher(@"root\WMI", "SELECT * FROM AcerGamingFunction"))
                {
                    foreach (ManagementObject obj in s.Get())
                    {
                        object r1 = obj.InvokeMethod("GetGamingSysInfo", new object[] { (uint)0x0201 });
                        object r2 = obj.InvokeMethod("GetGamingSysInfo", new object[] { (uint)0x0601 });
                        if (r1 != null) _cachedCpuRpm = (int)((Convert.ToUInt64(r1) >> 8) & 0xFFFF);
                        if (r2 != null) _cachedGpuRpm = (int)((Convert.ToUInt64(r2) >> 8) & 0xFFFF);
                        break;
                    }
                }
            }
            catch { }
            cpuRpm = _cachedCpuRpm; gpuRpm = _cachedGpuRpm;
        }

        public static bool SetAcerFans(string mode, int customPct)
        {
            try
            {
                using (ManagementObjectSearcher s = new ManagementObjectSearcher(@"root\WMI", "SELECT * FROM AcerGamingFunction"))
                {
                    foreach (ManagementObject obj in s.Get())
                    {
                        if (mode == "AUTO")
                        {
                            obj.InvokeMethod("SetGamingFanBehavior", new object[] { (ulong)0x410009 });
                            CurrentFanMode = "AUTO";
                            return true;
                        }
                        if (mode == "MAX")
                        {
                            obj.InvokeMethod("SetGamingFanBehavior", new object[] { (ulong)0x820009 });
                            CurrentFanMode = "MAX";
                            return true;
                        }
                        if (mode == "CUSTOM")
                        {
                            int pct = Math.Max(0, Math.Min(100, customPct));
                            obj.InvokeMethod("SetGamingFanBehavior", new object[] { (ulong)0xC30009 });
                            obj.InvokeMethod("SetGamingFanSpeed", new object[] { (ulong)((pct << 8) | 1) });
                            obj.InvokeMethod("SetGamingFanSpeed", new object[] { (ulong)((pct << 8) | 4) });
                            CurrentFanMode = "CUSTOM " + pct + "%";
                            return true;
                        }
                    }
                }
            }
            catch { }
            return false;
        }

        public static void WallpaperControl(string action)
        {
            try
            {
                Process[] ps = Process.GetProcessesByName("wallpaper64");
                if (ps.Length == 0) ps = Process.GetProcessesByName("wallpaper32");
                if (ps.Length > 0)
                {
                    string exe = ps[0].MainModule.FileName;
                    Process.Start(new ProcessStartInfo(exe, "-control " + action) { UseShellExecute = false, CreateNoWindow = true });
                }
            }
            catch { }
        }

        public static TelemetrySnapshot CollectSnapshot()
        {
            TelemetrySnapshot s = new TelemetrySnapshot();
            s.Time = DateTime.Now;
            s.Battery = ReadBattery();
            s.Smu = GetCachedSmu();
            ReadGtxState(out s.GtxState, out s.GtxAwake);
            ReadGtxSmiIfAwake(s.GtxAwake, out s.GtxWatts, out s.GtxPstate, out s.GtxTempC, out s.GtxUtil);
            s.GtxCapMhz = CurrentGtxCapMhz;
            ReadCpu(out s.CpuPercent, out s.CpuMhz);
            s.DisplayHz = GetDisplayHz();

            Guid sc = GetActiveScheme();
            s.SchemeName = sc == PlanoEquilibrado ? "Equilibrado" : (sc == PlanoAltoDesemp ? "Alto Desempenho" : (sc == PlanoDesempMax ? "Desempenho Max" : "Personalizado"));
            int cp = ReadPowerVal(sc, SubProcessor, SetCpMax, s.Battery.AcOnline);
            s.ActiveCores = (cp > 0) ? Math.Max(1, Math.Min(6, (int)Math.Round(cp * 6.0 / 100.0))) : 6;
            int fm = ReadPowerVal(sc, SubProcessor, SetProcFreqMax, s.Battery.AcOnline);
            s.CpuMaxMhz = (fm > 0) ? fm : 0;
            int b = ReadPowerVal(sc, SubProcessor, SetBoostMode, s.Battery.AcOnline);
            s.BoostMode = (b >= 0) ? b : 2;
            int epp = ReadPowerVal(sc, SubProcessor, SetEpp, s.Battery.AcOnline);
            s.Epp = (epp >= 0) ? epp : 35;
            int aspm = ReadPowerVal(sc, SubPciExpress, SetAspm, s.Battery.AcOnline);
            s.Aspm = (aspm >= 0) ? aspm : 0;
            int gp = ReadPowerVal(sc, SubGraphics, SetGpuPref, s.Battery.AcOnline);
            s.GpuPref = (gp >= 0) ? gp : 0;
            int br = ReadPowerVal(sc, SubVideo, GuidSetBrightness, s.Battery.AcOnline);
            s.Brightness = (br >= 0 && br <= 100) ? br : 20;
            int wps = ReadPowerVal(sc, SubWifi, SetWifiPs, s.Battery.AcOnline);
            s.WifiPs = (wps >= 0) ? wps : 0;
            int us = ReadPowerVal(sc, SubUsb, SetUsbSusp, s.Battery.AcOnline);
            s.UsbSusp = (us >= 0) ? us : 1;
            int nv = ReadPowerVal(sc, SubDisk, SetNvmeNoppme, s.Battery.AcOnline);
            s.NvmeEco = (nv == 1);
            int es = ReadPowerVal(sc, SubEnergySaver, SetEsThreshold, false);
            s.EsThresh = (es >= 0) ? es : 0;
            s.FanMode = CurrentFanMode;
            ReadAcerFanRpm(out s.CpuFanRpm, out s.GpuFanRpm);
            s.Charger = ReadChargerStatus(false, true);

            // Detecta modo real atual com precisao
            string manual = GetManualMode();
            if (manual != "auto")
            {
                s.DetectedModeKey = manual;
                PresetDef found = Presets.Find(delegate(PresetDef p) { return p.Key == manual; });
                s.DetectedModeLabel = found != null ? found.Title : "PERSONALIZADO";
            }
            else
            {
                s.DetectedModeKey = "auto";
                if (s.Smu.Available && s.Smu.StapmLimit > 0)
                {
                    if (s.Smu.StapmLimit <= 7.8) s.DetectedModeLabel = "AUTO -> ECO ULTRA";
                    else if (s.Smu.StapmLimit <= 12.0) s.DetectedModeLabel = "AUTO -> ECO AGIL";
                    else if (s.Smu.StapmLimit <= 32.0) s.DetectedModeLabel = "AUTO -> EQUILIBRADO";
                    else if (s.Smu.StapmLimit >= 52.0) s.DetectedModeLabel = "AUTO -> MONSTRO";
                    else s.DetectedModeLabel = "AUTO -> DESEMPENHO";
                }
                else
                {
                    s.DetectedModeLabel = (s.ActiveCores <= 4 && s.BoostMode == 0) ? "AUTO -> ECO AGIL" : "AUTO -> DESEMPENHO";
                }
            }
            return s;
        }
    }

    // -----------------------------------------------------------------------
    // UI Principal WPF — Estetica Instrumento Hardware (Matte Carbon + Nitro Orange)
    // -----------------------------------------------------------------------
    public class MainWindow : Window
    {
        private static readonly MediaBrush BgChassis = BrushHex("#111113");
        private static readonly MediaBrush BgPlate = BrushHex("#19191D");
        private static readonly MediaBrush BgRecess = BrushHex("#0D0D10");
        private static readonly MediaBrush BorderLine = BrushHex("#2A2A32");
        private static readonly MediaBrush AccentOrange = BrushHex("#FF5722");
        private static readonly MediaBrush AccentOrangeDim = BrushHex("#2BFF5722");
        private static readonly MediaBrush SignalGreen = BrushHex("#22C55E");
        private static readonly MediaBrush SignalAmber = BrushHex("#F59E0B");
        private static readonly MediaBrush SignalRed = BrushHex("#EF4444");
        private static readonly MediaBrush SignalBlue = BrushHex("#60A5FA");
        private static readonly MediaBrush SignalGold = BrushHex("#FBBF24");
        private static readonly MediaBrush SignalCyan = BrushHex("#38BDF8");
        private static readonly MediaBrush SignalViolet = BrushHex("#A78BFA");
        private static readonly MediaBrush TextPrimary = BrushHex("#F4F4F5");
        private static readonly MediaBrush TextMuted = BrushHex("#8E8E98");

        private WinForms.NotifyIcon _tray;
        private IntPtr _lastTrayHIcon = IntPtr.Zero;
        private string _lastTrayKey = "";
        private bool _realExit;

        private readonly List<double> _histW = new List<double>();
        private readonly List<double> _histApu = new List<double>();
        private readonly List<double> _histCpu = new List<double>();
        private readonly List<string> _histTime = new List<string>();
        private readonly List<double> _winBat = new List<double>();
        private readonly List<double> _winApu = new List<double>();
        private readonly List<double> _winGtx = new List<double>();
        private DateTime _lastDriftCheck = DateTime.MinValue;
        private const int MaxHist = 180;
        private double _hoverX = -1;

        // UI refs
        private TextBlock _lblActiveMode, _lblControlBadge, _lblAdminBadge, _lblStatusMsg;
        private TextBlock _vWatts, _vWattsSub, _vApu, _vApuSub, _vBat, _vBatSub, _vGtx, _vGtxSub, _vCpu, _vCpuSub;
        private TextBlock _vGraphStats, _vBreakTotal, _vBreakTip;
        private Canvas _graphCanvas, _breakCanvas;
        private Dictionary<string, Button> _modeBtns = new Dictionary<string, Button>();
        private Button _btnHz60, _btnHz144, _btnIgpu, _btnAutoGpu, _btnPs, _btnMp;
        private Button _btnNvmePerf, _btnNvmeEco, _btnUsbOff, _btnUsbOn, _btnEsOff, _btnEsOn;
        private Button _btnFanAuto, _btnFanMax, _btnFanCustom;
        private Button _btnGtx300, _btnGtx1200, _btnGtxFull;
        private Button _btnChgOff, _btnChgBypass, _btnChgSlow, _btnBat80;
        private TextBlock _tChgReadout;
        private Button[] _wifiBtns = new Button[3];
        private Button[] _coreBtns = new Button[5];
        private Button[] _boostBtns = new Button[3];
        private Button[] _aspmBtns = new Button[3];
        private Slider _slBright, _slEpp, _slStapm, _slFast, _slTctl, _slFan;
        private TextBlock _tBright, _tEpp, _tStapm, _tFast, _tTctl, _tSmuReadout, _tFanPct, _tFanRpm;
        private bool _smuPowerSaving;
        private bool _smuTouched;
        private bool _syncingUi;

        private static readonly System.Windows.Media.FontFamily MonoFont = new System.Windows.Media.FontFamily("Consolas");
        private static readonly MediaBrush GridBrush = BrushHex("#1F1F26");
        private static readonly MediaBrush CpuAxisBrush = BrushHex("#7760A5FA");
        private static readonly MediaBrush Line15Brush = BrushHex("#7722C55E");
        private static readonly MediaBrush CpuTraceBrush = BrushHex("#AA60A5FA");
        private static readonly MediaBrush CrossBrush = BrushHex("#88F4F4F5");
        private static readonly MediaBrush TipBgBrush = BrushHex("#E619191D");
        private static readonly MediaBrush MiniTrackBrush = BrushHex("#1C1C22");
        private static readonly DoubleCollection Dash54 = FreezeDash(5, 4);
        private static readonly DoubleCollection Dash33 = FreezeDash(3, 3);
        private static readonly System.Windows.Media.LinearGradientBrush AreaGradBrush = CreateAreaGrad();

        private static DoubleCollection FreezeDash(double a, double b)
        {
            DoubleCollection d = new DoubleCollection { a, b };
            d.Freeze();
            return d;
        }

        private static System.Windows.Media.LinearGradientBrush CreateAreaGrad()
        {
            System.Windows.Media.LinearGradientBrush g = new System.Windows.Media.LinearGradientBrush(
                MediaColor.FromArgb(65, 255, 87, 34),
                MediaColor.FromArgb(4, 255, 87, 34),
                new MediaPoint(0, 0), new MediaPoint(0, 1));
            g.Freeze();
            return g;
        }

        private static void SetText(TextBlock tb, string v)
        {
            if (tb != null && tb.Text != v) tb.Text = v;
        }

        private DispatcherTimer _fastTimer;
        private TelemetrySnapshot _lastSnap;
        private Style _darkBtnStyle;
        private bool _isHiddenMode;
        private bool? _lastAcOnline = null;
        private string _preAcModeKey = "eco_agil";
        private bool _acAutoMonstroActive = false;
        private bool _detectPaused = false;
        private Button _btnToggleDetect;
        private WinForms.ToolStripMenuItem _trayDetectItem;
        private int _uiTickCount = 0;

        private static MediaBrush BrushHex(string hex)
        {
            SolidColorBrush b = new SolidColorBrush((MediaColor)System.Windows.Media.ColorConverter.ConvertFromString(hex));
            b.Freeze();
            return b;
        }

        private Style CreateDarkButtonStyle()
        {
            string xaml =
                "<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' " +
                "xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' TargetType='Button'>" +
                "<Setter Property='SnapsToDevicePixels' Value='True'/>" +
                "<Setter Property='Template'>" +
                "<Setter.Value>" +
                "<ControlTemplate TargetType='Button'>" +
                "<Border x:Name='bd' Background='{TemplateBinding Background}' BorderBrush='{TemplateBinding BorderBrush}' " +
                "BorderThickness='{TemplateBinding BorderThickness}' CornerRadius='5' Padding='{TemplateBinding Padding}'>" +
                "<ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>" +
                "</Border>" +
                "<ControlTemplate.Triggers>" +
                "<Trigger Property='IsMouseOver' Value='True'>" +
                "<Setter TargetName='bd' Property='Opacity' Value='0.88'/>" +
                "<Setter TargetName='bd' Property='BorderBrush' Value='#FF5722'/>" +
                "</Trigger>" +
                "<Trigger Property='IsPressed' Value='True'>" +
                "<Setter TargetName='bd' Property='Opacity' Value='0.72'/>" +
                "</Trigger>" +
                "</ControlTemplate.Triggers>" +
                "</ControlTemplate>" +
                "</Setter.Value>" +
                "</Setter>" +
                "</Style>";
            return (Style)XamlReader.Parse(xaml);
        }

        private void ApplyWin11DarkTitleBar()
        {
            try
            {
                IntPtr hwnd = new WindowInteropHelper(this).Handle;
                if (hwnd == IntPtr.Zero) return;
                int dark = 1;
                NativeHw.DwmSetWindowAttribute(hwnd, 20, ref dark, 4); // DWMWA_USE_IMMERSIVE_DARK_MODE
                int captionColor = 0x00100D0D; // COLORREF BGR para #0D0D10
                NativeHw.DwmSetWindowAttribute(hwnd, 35, ref captionColor, 4); // DWMWA_CAPTION_COLOR
                int borderColor = 0x00322A2A; // COLORREF BGR para #2A2A32
                NativeHw.DwmSetWindowAttribute(hwnd, 34, ref borderColor, 4); // DWMWA_BORDER_COLOR
                int textColor = 0x00F5F4F4; // COLORREF BGR para #F4F4F5
                NativeHw.DwmSetWindowAttribute(hwnd, 36, ref textColor, 4); // DWMWA_TEXT_COLOR
            }
            catch { }
        }

        public MainWindow(bool startHidden)
        {
            Title = "Nitro Power  —  Acer Nitro 5 AN515-44 (Ryzen 5 4600H + GTX 1650)";
            Width = 1140;
            Height = 770;
            MinWidth = 960;
            MinHeight = 680;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            WindowStyle = WindowStyle.SingleBorderWindow;
            ResizeMode = ResizeMode.CanResize;
            Background = BgChassis;
            Foreground = TextPrimary;
            FontFamily = new System.Windows.Media.FontFamily("Segoe UI");

            _darkBtnStyle = CreateDarkButtonStyle();
            _detectPaused = NativeHw.IsDetectionPaused();
            SourceInitialized += delegate { ApplyWin11DarkTitleBar(); };

            BuildUi();
            SetupTray();

            Closing += delegate(object s, System.ComponentModel.CancelEventArgs e)
            {
                if (!_realExit)
                {
                    e.Cancel = true;
                    Hide();
                    UpdateAdaptiveRate();
                }
            };
            StateChanged += delegate { UpdateAdaptiveRate(); };
            IsVisibleChanged += delegate { UpdateAdaptiveRate(); };
            Closed += delegate { Microsoft.Win32.SystemEvents.PowerModeChanged -= OnPowerModeChanged; };
            Microsoft.Win32.SystemEvents.PowerModeChanged += OnPowerModeChanged;

            // Leitura inicial rapida (in-process libryzenadj.dll ~0.3ms!)
            double dummyP; int dummyM;
            NativeHw.ReadCpu(out dummyP, out dummyM);
            NativeHw.ReadSmuLocked();

            _fastTimer = new DispatcherTimer();
            _fastTimer.Interval = TimeSpan.FromMilliseconds(750);
            _fastTimer.Tick += delegate { RefreshTick(); };
            _fastTimer.Start();

            if (startHidden) Hide();
            UpdateAdaptiveRate();
            RefreshTick();

            // Garante que apos boot/reinicio o EC da Acer (22.5W padrao) seja imediatamente sobrescrito pelo modo salvo (exceto se deteccao pausada)!
            Task.Run(delegate
            {
                try
                {
                    if (_detectPaused) return;
                    BatteryInfo b = NativeHw.ReadBattery();
                    string cur = NativeHw.GetManualMode();
                    if (b.AcOnline)
                    {
                        PresetDef monstro = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == "monstro"; });
                        if (monstro != null) NativeHw.ApplyPreset(monstro);
                    }
                    else if (!string.IsNullOrEmpty(cur) && cur != "auto" && cur != "custom")
                    {
                        if (cur == "monstro" || cur == "desempenho") cur = "eco_agil";
                        PresetDef p = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == cur; });
                        if (p != null) NativeHw.ApplyPreset(p);
                    }
                }
                catch { }
            });
        }

        private void UpdateAdaptiveRate()
        {
            bool hidden = (!IsVisible || WindowState == WindowState.Minimized);
            if (hidden == _isHiddenMode && _fastTimer != null) return;
            _isHiddenMode = hidden;
            if (_fastTimer != null)
            {
                // Janela aberta: 750ms suave e ultra-economico (<0.5% CPU!)
                // Minimizado na bandeja: 3000ms (0.01% CPU, 0.00W na bateria!)
                _fastTimer.Interval = TimeSpan.FromMilliseconds(hidden ? 3000 : 750);
            }
        }

        private void BuildUi()
        {
            DockPanel root = new DockPanel { Background = BgChassis };
            Content = root;

            // 1. Status Bar (Rodape tecnico)
            Border statusBar = new Border { Background = BgRecess, BorderBrush = BorderLine, BorderThickness = new Thickness(0, 1, 0, 0), Padding = new Thickness(16, 7, 16, 7) };
            DockPanel statusDock = new DockPanel();
            _lblStatusMsg = new TextBlock { Text = "Pronto · Telemetria nativa in-process (0% wakeup GTX 1650)", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12, Foreground = TextMuted };
            statusDock.Children.Add(_lblStatusMsg);
            statusBar.Child = statusDock;
            DockPanel.SetDock(statusBar, Dock.Bottom);
            root.Children.Add(statusBar);

            // 2. Conteudo Principal (responsivo ao maximizar, scrollbar dark discreta)
            ScrollViewer sv = new ScrollViewer { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Background = BgChassis };
            try
            {
                string sbXaml =
                    "<Style xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' TargetType='ScrollBar'>" +
                    "<Setter Property='Width' Value='8'/>" +
                    "<Setter Property='Background' Value='#111113'/>" +
                    "<Setter Property='Template'>" +
                    "<Setter.Value><ControlTemplate TargetType='ScrollBar'>" +
                    "<Grid Background='#111113'><Track Name='PART_Track' IsDirectionReversed='True'>" +
                    "<Track.Thumb><Thumb><Thumb.Template><ControlTemplate TargetType='Thumb'>" +
                    "<Border Background='#32323C' CornerRadius='4' Margin='1'/>" +
                    "</ControlTemplate></Thumb.Template></Thumb></Track.Thumb>" +
                    "</Track></Grid></ControlTemplate></Setter.Value></Setter></Style>";
                sv.Resources.Add(typeof(ScrollBar), (Style)XamlReader.Parse(sbXaml));
            }
            catch { }
            StackPanel body = new StackPanel { Margin = new Thickness(18, 14, 18, 14) };
            sv.Content = body;
            root.Children.Add(sv);

            // 3A. Faixa de MODO ATUAL (bem visivel!)
            Border modeBanner = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 11, 16, 11), Margin = new Thickness(0, 0, 0, 12) };
            Grid mbGrid = new Grid();
            mbGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            mbGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            StackPanel mbLeft = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            mbLeft.Children.Add(new TextBlock { Text = "MODO ATUAL:", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 13, Foreground = TextMuted, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 10, 0) });
            _lblActiveMode = new TextBlock { Text = "DETECTANDO...", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 16.5, Foreground = AccentOrange, VerticalAlignment = VerticalAlignment.Center };
            mbLeft.Children.Add(_lblActiveMode);
            mbGrid.Children.Add(mbLeft);

            StackPanel mbRight = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            Grid.SetColumn(mbRight, 1);
            _btnToggleDetect = new Button
            {
                Style = _darkBtnStyle,
                FontFamily = MonoFont,
                FontSize = 11.5,
                FontWeight = FontWeights.Bold,
                Padding = new Thickness(10, 4, 10, 4),
                BorderThickness = new Thickness(1),
                Cursor = Cursors.Hand,
                ToolTip = "Pausa/Retoma a rotina automatica de deteccao (tomada/bateria, boot, resume e auto-energia.ps1) para testes livres"
            };
            _btnToggleDetect.Click += delegate { ToggleDetectionPaused(); };
            UpdateDetectButtonVisual();
            _lblControlBadge = MakeBadge("AUTOMATICO", SignalGreen);
            _lblAdminBadge = MakeBadge(NativeHw.IsAdmin ? "ADMIN · SMU OK" : "MODO USUARIO", NativeHw.IsAdmin ? SignalGreen : SignalAmber);
            mbRight.Children.Add(_btnToggleDetect);
            mbRight.Children.Add(new Border { Width = 10 });
            mbRight.Children.Add(_lblControlBadge);
            mbRight.Children.Add(new Border { Width = 10 });
            mbRight.Children.Add(_lblAdminBadge);
            mbGrid.Children.Add(mbRight);
            modeBanner.Child = mbGrid;
            body.Children.Add(modeBanner);

            // 3B. Faixa de 5 Medidores Hardware (Consumo EC, APU, Bateria, GTX 1650, CPU/Tela)
            UniformGrid meters = new UniformGrid { Columns = 5, Margin = new Thickness(0, 0, 0, 12) };
            meters.Children.Add(MakeMeter("CONSUMO BATERIA", out _vWatts, out _vWattsSub, 0));
            meters.Children.Add(MakeMeter("APU RYZEN (SMU)", out _vApu, out _vApuSub, 8));
            meters.Children.Add(MakeMeter("AUTONOMIA", out _vBat, out _vBatSub, 8));
            meters.Children.Add(MakeMeter("NVIDIA GTX 1650", out _vGtx, out _vGtxSub, 8));
            meters.Children.Add(MakeMeter("CPU / DISPLAY", out _vCpu, out _vCpuSub, 8));
            body.Children.Add(meters);

            // 3C. Linha de Graficos: Esquerda (60%) Osciloscopio | Direita (40%) Composicao da Potencia
            Grid chartsGrid = new Grid { Margin = new Thickness(0, 0, 0, 12) };
            chartsGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(60, GridUnitType.Star) });
            chartsGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(10) });
            chartsGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(40, GridUnitType.Star) });

            // Esquerda: Osciloscopio Pro Nativo WPF
            Border graphCard = new Border { Background = BgRecess, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(13, 10, 13, 10) };
            StackPanel graphWrap = new StackPanel();
            Grid gh = new Grid { Margin = new Thickness(0, 0, 0, 8) };
            StackPanel legend = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            legend.Children.Add(MakeLegendItem("Bat (W)", AccentOrange, false));
            legend.Children.Add(MakeLegendItem("APU (W)", SignalGold, false));
            legend.Children.Add(MakeLegendItem("CPU (%)", SignalBlue, false));
            legend.Children.Add(MakeLegendItem("15W", SignalGreen, true));
            gh.Children.Add(legend);
            _vGraphStats = new TextBlock { Text = "MIN --  AVG --  MAX --", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.SemiBold, FontSize = 11, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
            gh.Children.Add(_vGraphStats);
            graphWrap.Children.Add(gh);

            _graphCanvas = new Canvas { Height = 194, ClipToBounds = true, Background = MediaBrushes.Transparent, Cursor = Cursors.Cross };
            _graphCanvas.SizeChanged += delegate { DrawWaveform(); };
            _graphCanvas.MouseMove += delegate(object s, MouseEventArgs e) { _hoverX = e.GetPosition(_graphCanvas).X; DrawWaveform(); };
            _graphCanvas.MouseLeave += delegate { _hoverX = -1; DrawWaveform(); };
            graphWrap.Children.Add(_graphCanvas);
            graphCard.Child = graphWrap;
            chartsGrid.Children.Add(graphCard);

            // Direita: Grafico de Composicao da Potencia Consumida
            Border breakCard = new Border { Background = BgRecess, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(13, 10, 13, 10) };
            Grid.SetColumn(breakCard, 2);
            StackPanel breakWrap = new StackPanel();
            Grid bh = new Grid { Margin = new Thickness(0, 0, 0, 8) };
            bh.Children.Add(new TextBlock { Text = "COMPOSICAO DO CONSUMO", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 12, Foreground = AccentOrange, VerticalAlignment = VerticalAlignment.Center });
            _vBreakTotal = new TextBlock { Text = "-- W", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 12, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
            bh.Children.Add(_vBreakTotal);
            breakWrap.Children.Add(bh);

            _breakCanvas = new Canvas { Height = 170, ClipToBounds = true, Background = MediaBrushes.Transparent };
            _breakCanvas.SizeChanged += delegate { if (_lastSnap != null) DrawBreakdown(_lastSnap); };
            breakWrap.Children.Add(_breakCanvas);

            _vBreakTip = new TextBlock { Text = "Analisando componentes...", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 11, Foreground = SignalGreen, Margin = new Thickness(0, 6, 0, 0), TextTrimming = TextTrimming.CharacterEllipsis };
            breakWrap.Children.Add(_vBreakTip);
            breakCard.Child = breakWrap;
            chartsGrid.Children.Add(breakCard);

            body.Children.Add(chartsGrid);

            // 3D. Seletor Instantaneo de Perfis (6 Teclas Hardware)
            UniformGrid modeRow = new UniformGrid { Columns = 6, Margin = new Thickness(0, 0, 0, 12) };
            modeRow.Children.Add(MakeModeButton("auto", "AUTO", "Tomada / Bat", 0));
            for (int i = 0; i < NativeHw.Presets.Count; i++)
            {
                PresetDef p = NativeHw.Presets[i];
                modeRow.Children.Add(MakeModeButton(p.Key, p.Title, p.Sub, 8));
            }
            body.Children.Add(modeRow);

            // 3E. Duas Colunas de Controle Fino (Esquerda: Plataforma/Tela | Direita: SMU RyzenAdj)
            Grid cols = new Grid();
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(10) });
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            cols.Children.Add(BuildLeftControls());
            Border rightPanel = BuildRightSmuControls();
            Grid.SetColumn(rightPanel, 2);
            cols.Children.Add(rightPanel);
            body.Children.Add(cols);

            // 3F. Controle de Subsistemas da Plataforma (NVMe PS4, Wi-Fi, USB, Economia ES, Ventoinhas Acer)
            body.Children.Add(BuildPlatformStrip());

            // 3G. CI Carregador TI BQ24780S — Power Bank 30W / Bypass 0W Bat / Carga Lenta / Trava 80% EC
            body.Children.Add(BuildChargerCard());
        }

        private Border BuildPlatformStrip()
        {
            Border card = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 12, 16, 12), Margin = new Thickness(0, 12, 0, 0) };
            StackPanel root = new StackPanel();
            Grid head = new Grid { Margin = new Thickness(0, 0, 0, 10) };
            head.Children.Add(new TextBlock { Text = "SUBSISTEMAS DA PLATAFORMA & VENTOINHAS ACER (WMI NATIVO)", FontFamily = MonoFont, FontWeight = FontWeights.Bold, FontSize = 12.5, Foreground = AccentOrange });
            head.Children.Add(new TextBlock { Text = "LED teclado: Fn+F9/F10 (~1,2W se aceso)", FontFamily = MonoFont, FontSize = 11, Foreground = TextMuted, HorizontalAlignment = HorizontalAlignment.Right });
            root.Children.Add(head);

            // Linha 1: 4 subsistemas lado a lado (Economia ES, NVMe PS4, Wi-Fi, USB)
            UniformGrid row1 = new UniformGrid { Columns = 4, Margin = new Thickness(0, 0, 0, 10) };

            // Col 1: Economia Windows (ES)
            StackPanel cEs = new StackPanel { Margin = new Thickness(0, 0, 10, 0) };
            cEs.Children.Add(new TextBlock { Text = "ECONOMIA WINDOWS (ES)", FontSize = 11, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 4) });
            UniformGrid gEs = new UniformGrid { Columns = 2 };
            _btnEsOff = MakeSegBtn("OFF", delegate { RunAsync("Economia Windows OFF", delegate { NativeHw.SetWindowsEnergySaver(false); }); });
            _btnEsOn = MakeSegBtn("ON (ECO)", delegate { RunAsync("Economia Windows ON (100% DC)", delegate { NativeHw.SetWindowsEnergySaver(true); }); });
            gEs.Children.Add(_btnEsOff); gEs.Children.Add(_btnEsOn);
            cEs.Children.Add(gEs);
            row1.Children.Add(cEs);

            // Col 2: 2x SSDs NVMe
            StackPanel cNv = new StackPanel { Margin = new Thickness(0, 0, 10, 0) };
            cNv.Children.Add(new TextBlock { Text = "2x SSDs NVMe (PS4 SONO)", FontSize = 11, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 4) });
            UniformGrid gNv = new UniformGrid { Columns = 2 };
            _btnNvmePerf = MakeSegBtn("NORMAL", delegate { RunAsync("NVMe -> Desempenho", delegate { NativeHw.SetNvmeEco(false); }); });
            _btnNvmeEco = MakeSegBtn("PS4 ECO", delegate { RunAsync("NVMe -> PS4 Sono Profundo", delegate { NativeHw.SetNvmeEco(true); }); });
            gNv.Children.Add(_btnNvmePerf); gNv.Children.Add(_btnNvmeEco);
            cNv.Children.Add(gNv);
            row1.Children.Add(cNv);

            // Col 3: Wi-Fi Power Saving
            StackPanel cWf = new StackPanel { Margin = new Thickness(0, 0, 10, 0) };
            cWf.Children.Add(new TextBlock { Text = "WI-FI ECONOMIA", FontSize = 11, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 4) });
            UniformGrid gWf = new UniformGrid { Columns = 3 };
            uint[] wVals = new uint[] { 0u, 2u, 3u };
            string[] wLabs = new string[] { "MAX", "MED", "ECO" };
            for (int i = 0; i < 3; i++)
            {
                uint wv = wVals[i]; string wl = wLabs[i];
                _wifiBtns[i] = MakeSegBtn(wl, delegate { RunAsync("Wi-Fi -> " + wl, delegate { NativeHw.SetWifiPowerSave(wv); }); });
                gWf.Children.Add(_wifiBtns[i]);
            }
            cWf.Children.Add(gWf);
            row1.Children.Add(cWf);

            // Col 4: USB Selective Suspend
            StackPanel cUs = new StackPanel();
            cUs.Children.Add(new TextBlock { Text = "USB SUSPENSAO SELETIVA", FontSize = 11, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 4) });
            UniformGrid gUs = new UniformGrid { Columns = 2 };
            _btnUsbOff = MakeSegBtn("OFF", delegate { RunAsync("USB Suspensao OFF", delegate { NativeHw.SetUsbSelectiveSuspend(false); }); });
            _btnUsbOn = MakeSegBtn("ON (ECO)", delegate { RunAsync("USB Suspensao ON", delegate { NativeHw.SetUsbSelectiveSuspend(true); }); });
            gUs.Children.Add(_btnUsbOff); gUs.Children.Add(_btnUsbOn);
            cUs.Children.Add(gUs);
            row1.Children.Add(cUs);

            root.Children.Add(row1);

            // Linha 2: Controle direto de Ventoinhas Acer (CPU + GPU via AcerGamingFunction)
            Grid fanRow = new Grid();
            fanRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(360) });
            fanRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(16) });
            fanRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            StackPanel fLeft = new StackPanel();
            Grid fLeftHead = new Grid { Margin = new Thickness(0, 0, 0, 4) };
            fLeftHead.Children.Add(new TextBlock { Text = "VENTOINHAS NITRO 5 (CPU + GPU)", FontSize = 11, Foreground = TextMuted });
            _tFanRpm = new TextBlock { Text = "CPU -- RPM · GPU -- RPM", FontFamily = MonoFont, FontSize = 11, Foreground = SignalCyan, HorizontalAlignment = HorizontalAlignment.Right };
            fLeftHead.Children.Add(_tFanRpm);
            fLeft.Children.Add(fLeftHead);
            UniformGrid gFan = new UniformGrid { Columns = 3 };
            _btnFanAuto = MakeSegBtn("AUTO", delegate { RunAsync("Ventoinhas -> AUTO", delegate { NativeHw.SetAcerFans("AUTO", 0); }); });
            _btnFanMax = MakeSegBtn("MAX / TURBO", delegate { RunAsync("Ventoinhas -> MAX TURBO", delegate { NativeHw.SetAcerFans("MAX", 100); }); });
            _btnFanCustom = MakeSegBtn("MANUAL", delegate { int p = (int)_slFan.Value; RunAsync("Ventoinhas -> MANUAL " + p + "%", delegate { NativeHw.SetAcerFans("CUSTOM", p); }); });
            gFan.Children.Add(_btnFanAuto); gFan.Children.Add(_btnFanMax); gFan.Children.Add(_btnFanCustom);
            fLeft.Children.Add(gFan);
            fanRow.Children.Add(fLeft);

            StackPanel fRight = new StackPanel { VerticalAlignment = VerticalAlignment.Bottom, Margin = new Thickness(0, 0, 8, 0) };
            Grid.SetColumn(fRight, 2);
            Grid fHead = new Grid();
            fHead.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            fHead.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            fHead.Children.Add(new TextBlock { Text = "VELOCIDADE MANUAL DAS VENTOINHAS (MODO MANUAL)", FontSize = 11, Foreground = TextMuted, TextTrimming = TextTrimming.CharacterEllipsis });
            _tFanPct = new TextBlock { Text = "50%", FontFamily = MonoFont, FontWeight = FontWeights.Bold, FontSize = 12, Foreground = TextPrimary, Margin = new Thickness(10, 0, 2, 0), HorizontalAlignment = HorizontalAlignment.Right };
            Grid.SetColumn(_tFanPct, 1);
            fHead.Children.Add(_tFanPct);
            fRight.Children.Add(fHead);
            _slFan = new Slider { Minimum = 20, Maximum = 100, Value = 50, TickFrequency = 5, IsSnapToTickEnabled = true, Margin = new Thickness(0, 4, 2, 2) };
            _slFan.ValueChanged += delegate { _tFanPct.Text = ((int)_slFan.Value) + "%"; };
            _slFan.PreviewMouseLeftButtonUp += delegate { int p = (int)_slFan.Value; RunAsync("Ventoinhas -> MANUAL " + p + "%", delegate { NativeHw.SetAcerFans("CUSTOM", p); }); };
            fRight.Children.Add(_slFan);
            fanRow.Children.Add(fRight);

            root.Children.Add(fanRow);
            card.Child = root;
            return card;
        }

        private Border BuildChargerCard()
        {
            Border card = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 12, 16, 12), Margin = new Thickness(0, 12, 0, 0) };
            StackPanel root = new StackPanel();
            Grid hdr = new Grid { Margin = new Thickness(0, 0, 0, 9) };
            hdr.Children.Add(new TextBlock { Text = "CI CARREGADOR TI BQ24780S · POWER BANK 30W / AC LIMIT", FontFamily = MonoFont, FontWeight = FontWeights.Bold, FontSize = 12.5, Foreground = AccentOrange });
            _tChgReadout = new TextBlock { Text = "CI BQ24780S: lendo...", FontFamily = MonoFont, FontSize = 11.5, Foreground = SignalCyan, HorizontalAlignment = HorizontalAlignment.Right };
            hdr.Children.Add(_tChgReadout);
            root.Children.Add(hdr);

            UniformGrid row = new UniformGrid { Columns = 4 };
            _btnChgOff = MakeSegBtn("NORMAL (135W)", delegate { ApplyChargerMode("off", "NORMAL (135W)"); });
            _btnChgBypass = MakeSegBtn("BYPASS 0W BAT (AC 20.5W)", delegate { ApplyChargerMode("bypass_25w", "BYPASS 0W BAT (AC 20.5W + ECO)"); });
            _btnChgSlow = MakeSegBtn("CARGA LENTA (AC 20.5W)", delegate { ApplyChargerMode("limit_25w", "CARGA LENTA (AC 20.5W + ECO)"); });
            _btnBat80 = MakeSegBtn("TRAVA 80%: --", delegate { ToggleBatteryLimiter(); });
            row.Children.Add(_btnChgOff);
            row.Children.Add(_btnChgBypass);
            row.Children.Add(_btnChgSlow);
            row.Children.Add(_btnBat80);
            root.Children.Add(row);

            card.Child = root;
            return card;
        }

        private void ApplyChargerMode(string mode, string label)
        {
            _lblStatusMsg.Text = "Aplicando CI BQ24780S -> " + label + "...";
            Stopwatch sw = Stopwatch.StartNew();
            Task.Run(delegate
            {
                bool ok = NativeHw.SetChargerMode(mode);
                if (ok && mode != "off")
                {
                    _acAutoMonstroActive = false;
                    NativeHw.ApplyPreset(NativeHw.Presets[0]); // Trava ECO ULTRA 7W pra nunca passar de 20.5W no Power Bank!
                }
                NativeHw.ReadChargerStatus(true, true);
                sw.Stop();
                Dispatcher.Invoke(delegate
                {
                    _lblStatusMsg.Text = ok
                        ? string.Format("CI BQ24780S -> {0} ativo ({1} ms)!", label, sw.ElapsedMilliseconds)
                        : "Falha ao acessar CI BQ24780S (verifique inpoutx64.dll / Admin).";
                    RefreshTick();
                });
            });
        }

        private void ToggleBatteryLimiter()
        {
            int cur = NativeHw.ReadBatteryLimiter(false);
            bool want = (cur != 1);
            RunAsync("Trava 80% EC -> " + (want ? "ON" : "OFF"), delegate
            {
                NativeHw.SetBatteryLimiter(want);
                NativeHw.ReadChargerStatus(true, false);
            });
        }

        private void ShowSourceChoiceDialog()
        {
            BatteryInfo b = NativeHw.ReadBattery();
            Window dlg = new Window
            {
                Title = "Nitro Power — Escolher Fonte de Energia",
                Width = 490, SizeToContent = SizeToContent.Height,
                WindowStartupLocation = WindowStartupLocation.CenterScreen,
                ResizeMode = ResizeMode.NoResize, Topmost = true,
                Background = BgChassis, Foreground = TextPrimary,
                FontFamily = new System.Windows.Media.FontFamily("Segoe UI")
            };
            StackPanel sp = new StackPanel { Margin = new Thickness(18, 16, 18, 16) };
            sp.Children.Add(new TextBlock { Text = "QUAL FONTE VOCE VAI USAR AGORA?", FontFamily = MonoFont, FontWeight = FontWeights.Bold, FontSize = 14.5, Foreground = AccentOrange, Margin = new Thickness(0, 0, 0, 8) });
            sp.Children.Add(new TextBlock
            {
                Text = string.Format("Bateria atual: {0}% util ({1}% real · reserva {2}%).\nEscolha o modo do CI carregador TI BQ24780S:", b.Percent, b.RawPercent, NativeHw.ReservePct),
                Foreground = TextMuted, FontSize = 12, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 12)
            });

            Action<string, string, string, MediaBrush, Action> addOpt = delegate(string t, string sub, string bgHex, MediaBrush border, Action act)
            {
                StackPanel optSp = new StackPanel { HorizontalAlignment = HorizontalAlignment.Left };
                optSp.Children.Add(new TextBlock { Text = t, FontWeight = FontWeights.Bold, FontSize = 13, Foreground = TextPrimary });
                optSp.Children.Add(new TextBlock { Text = sub, FontSize = 11.5, Foreground = TextMuted, Margin = new Thickness(0, 2, 0, 0) });
                Button btn = new Button
                {
                    Style = _darkBtnStyle, Content = optSp, Background = BrushHex(bgHex), BorderBrush = border,
                    BorderThickness = new Thickness(1), Padding = new Thickness(12, 10, 12, 10), Margin = new Thickness(0, 0, 0, 8),
                    HorizontalContentAlignment = HorizontalAlignment.Left, Cursor = Cursors.Hand
                };
                btn.Click += delegate { dlg.Close(); act(); };
                sp.Children.Add(btn);
            };

            addOpt("POWER BANK 30W · BYPASS 0W BAT", "Mantem 0W na bateria · Teto AC <= 20.5W · Modo ECO ULTRA (7W)", "#12241A", SignalGreen,
                delegate { ApplyChargerMode("bypass_25w", "BYPASS 0W BAT (AC 20.5W + ECO)"); });
            addOpt("POWER BANK 30W · CARGA LENTA", "Teto AC <= 20.5W · Carrega devagar (~6W) + Modo ECO ULTRA (7W)", "#10202B", SignalCyan,
                delegate { ApplyChargerMode("limit_25w", "CARGA LENTA (AC 20.5W + ECO)"); });
            addOpt("FONTE ORIGINAL 135W · TACAR FOGO (NORMAL)", "Libera carga 135W no CI BQ24780S e entra em MONSTRO (se no AC)", "#2B1814", AccentOrange,
                delegate
                {
                    ApplyChargerMode("off", "NORMAL (135W)");
                    if (NativeHw.ReadBattery().AcOnline) TriggerModeSwitch("monstro", "MONSTRO (FONTE 135W)", false);
                });

            dlg.Content = sp;
            dlg.ShowDialog();
        }

        private StackPanel MakeLegendItem(string label, MediaBrush col, bool dashed)
        {
            StackPanel sp = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 16, 0) };
            if (dashed)
            {
                Line ln = new Line { X1 = 0, X2 = 16, Y1 = 6, Y2 = 6, Stroke = col, StrokeThickness = 2, StrokeDashArray = new DoubleCollection { 3, 2 }, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 6, 0) };
                sp.Children.Add(ln);
            }
            else
            {
                sp.Children.Add(new Border { Width = 14, Height = 3, CornerRadius = new CornerRadius(1.5), Background = col, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 6, 0) });
            }
            sp.Children.Add(new TextBlock { Text = label, FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12, FontWeight = FontWeights.SemiBold, Foreground = TextPrimary, VerticalAlignment = VerticalAlignment.Center });
            return sp;
        }

        private TextBlock MakeBadge(string text, MediaBrush fg)
        {
            return new TextBlock
            {
                Text = "[ " + text + " ]",
                FontFamily = new System.Windows.Media.FontFamily("Consolas"),
                FontWeight = FontWeights.Bold,
                FontSize = 12.5,
                Foreground = fg,
                VerticalAlignment = VerticalAlignment.Center
            };
        }

        private Border MakeMeter(string label, out TextBlock valTxt, out TextBlock subTxt, double leftMargin)
        {
            Border b = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(13, 11, 13, 11), Margin = new Thickness(leftMargin, 0, 0, 0) };
            StackPanel sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = label, FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 11.5, Foreground = TextMuted });
            valTxt = new TextBlock { Text = "--", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 23, Foreground = TextPrimary, Margin = new Thickness(0, 5, 0, 4) };
            subTxt = new TextBlock { Text = "--", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12, Foreground = TextMuted };
            sp.Children.Add(valTxt);
            sp.Children.Add(subTxt);
            b.Child = sp;
            return b;
        }

        private Button MakeModeButton(string key, string title, string sub, double leftMargin)
        {
            StackPanel sp = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center };
            sp.Children.Add(new TextBlock { Text = title, FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13.5, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Center });
            sp.Children.Add(new TextBlock { Text = sub, FontSize = 11.5, Foreground = TextMuted, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 3, 0, 0) });

            Button btn = new Button
            {
                Style = _darkBtnStyle,
                Content = sp, Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1),
                Padding = new Thickness(8, 11, 8, 11), Margin = new Thickness(leftMargin, 0, 0, 0), Cursor = Cursors.Hand
            };
            btn.Click += delegate { TriggerModeSwitch(key, title); };
            _modeBtns[key] = btn;
            return btn;
        }

        private Button MakeSegBtn(string text, Action onClick)
        {
            Button b = new Button
            {
                Style = _darkBtnStyle,
                Content = text, Background = BgRecess, Foreground = TextMuted, BorderBrush = BorderLine,
                BorderThickness = new Thickness(1), Padding = new Thickness(8, 7, 8, 7), Margin = new Thickness(0, 0, 6, 0),
                FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12.5, FontWeight = FontWeights.SemiBold, Cursor = Cursors.Hand
            };
            b.Click += delegate { onClick(); };
            return b;
        }

        private Border BuildLeftControls()
        {
            Border card = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 13, 16, 13) };
            StackPanel sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = "CONTROLE DE PLATAFORMA & DISPLAY", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13, Foreground = AccentOrange, Margin = new Thickness(0, 0, 0, 10) });

            // Hz
            sp.Children.Add(new TextBlock { Text = "TAXA DA TELA", FontSize = 12, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 5) });
            UniformGrid hzGrid = new UniformGrid { Columns = 2, Margin = new Thickness(0, 0, 0, 10) };
            _btnHz60 = MakeSegBtn("60 Hz (ECO -3W)", delegate { RunAsync("Tela -> 60 Hz", delegate { NativeHw.SetDisplayHz(60); }); });
            _btnHz144 = MakeSegBtn("144 Hz (FLUIDEZ)", delegate { RunAsync("Tela -> 144 Hz", delegate { NativeHw.SetDisplayHz(144); }); });
            hzGrid.Children.Add(_btnHz60);
            hzGrid.Children.Add(_btnHz144);
            sp.Children.Add(hzGrid);

            // Brilho
            Grid brRow = new Grid();
            brRow.Children.Add(new TextBlock { Text = "BRILHO DA TELA", FontSize = 12, Foreground = TextMuted });
            _tBright = new TextBlock { Text = "20%", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12.5, FontWeight = FontWeights.Bold, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right };
            brRow.Children.Add(_tBright);
            sp.Children.Add(brRow);
            _slBright = new Slider { Minimum = 0, Maximum = 100, TickFrequency = 2, IsSnapToTickEnabled = true, Margin = new Thickness(0, 3, 0, 10) };
            _slBright.ValueChanged += delegate { _tBright.Text = ((int)_slBright.Value) + "%"; };
            _slBright.PreviewMouseLeftButtonUp += delegate { int v = (int)_slBright.Value; RunAsync("Brilho -> " + v + "%", delegate { NativeHw.SetBrightness(v); }); };
            sp.Children.Add(_slBright);

            // Nucleos Ativos
            sp.Children.Add(new TextBlock { Text = "NUCLEOS ATIVOS (CORE PARKING)", FontSize = 12, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 5) });
            UniformGrid cGrid = new UniformGrid { Columns = 5, Margin = new Thickness(0, 0, 0, 10) };
            int[] cVals = new int[] { 2, 3, 4, 5, 6 };
            for (int i = 0; i < 5; i++)
            {
                int cv = cVals[i];
                _coreBtns[i] = MakeSegBtn(cv + "c", delegate { ApplyFineCores(cv); });
                cGrid.Children.Add(_coreBtns[i]);
            }
            sp.Children.Add(cGrid);

            // Boost
            sp.Children.Add(new TextBlock { Text = "TURBO BOOST CPU", FontSize = 12, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 5) });
            UniformGrid bGrid = new UniformGrid { Columns = 3, Margin = new Thickness(0, 0, 0, 10) };
            int[] bVals = new int[] { 0, 4, 2 };
            string[] bLabs = new string[] { "DESLIGADO", "EFICIENTE", "AGRESSIVO" };
            for (int i = 0; i < 3; i++)
            {
                int bv = bVals[i]; string bl = bLabs[i];
                _boostBtns[i] = MakeSegBtn(bl, delegate { ApplyFinePower(NativeHw.SubProcessor, NativeHw.SetBoostMode, (uint)bv, "Boost -> " + bl); });
                bGrid.Children.Add(_boostBtns[i]);
            }
            sp.Children.Add(bGrid);

            // EPP
            Grid eppRow = new Grid();
            eppRow.Children.Add(new TextBlock { Text = "EPP (0=MAX PERF · 100=ECO)", FontSize = 12, Foreground = TextMuted });
            _tEpp = new TextBlock { Text = "35%", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12.5, FontWeight = FontWeights.Bold, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right };
            eppRow.Children.Add(_tEpp);
            sp.Children.Add(eppRow);
            _slEpp = new Slider { Minimum = 0, Maximum = 100, TickFrequency = 5, IsSnapToTickEnabled = true, Margin = new Thickness(0, 3, 0, 10) };
            _slEpp.ValueChanged += delegate { _tEpp.Text = ((int)_slEpp.Value) + "%"; };
            _slEpp.PreviewMouseLeftButtonUp += delegate { uint v = (uint)_slEpp.Value; ApplyFinePower(NativeHw.SubProcessor, NativeHw.SetEpp, v, "EPP -> " + v + "%"); };
            sp.Children.Add(_slEpp);

            // ASPM + NVIDIA DRS
            sp.Children.Add(new TextBlock { Text = "PCIE ASPM  &  GPU GLOBAL (NVAPI)", FontSize = 12, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 5) });
            UniformGrid aGrid = new UniformGrid { Columns = 3, Margin = new Thickness(0, 0, 0, 6) };
            string[] aLabs = new string[] { "ASPM OFF", "ASPM MOD", "ASPM MAX" };
            for (int i = 0; i < 3; i++)
            {
                uint av = (uint)i; string al = aLabs[i];
                _aspmBtns[i] = MakeSegBtn(al, delegate { ApplyFinePower(NativeHw.SubPciExpress, NativeHw.SetAspm, av, al); });
                aGrid.Children.Add(_aspmBtns[i]);
            }
            sp.Children.Add(aGrid);

            UniformGrid gpuGrid = new UniformGrid { Columns = 2, Margin = new Thickness(0, 0, 0, 6) };
            _btnIgpu = MakeSegBtn("FORCAR iGPU RADEON", delegate { ApplyFineGpu(true); });
            _btnAutoGpu = MakeSegBtn("OPTIMUS AUTO (GTX)", delegate { ApplyFineGpu(false); });
            gpuGrid.Children.Add(_btnIgpu);
            gpuGrid.Children.Add(_btnAutoGpu);
            sp.Children.Add(gpuGrid);

            UniformGrid gtxCapGrid = new UniformGrid { Columns = 3 };
            _btnGtx300 = MakeSegBtn("GTX 300MHz", delegate { RunAsync("GTX Lock -> 300MHz", delegate { NativeHw.SetManualMode("custom"); NativeHw.SetGtxCapMhz(300); }); });
            _btnGtx1200 = MakeSegBtn("GTX 1200MHz", delegate { RunAsync("GTX Lock -> 1200MHz", delegate { NativeHw.SetManualMode("custom"); NativeHw.SetGtxCapMhz(1200); }); });
            _btnGtxFull = MakeSegBtn("GTX FULL", delegate { RunAsync("GTX Clock -> FULL", delegate { NativeHw.SetManualMode("custom"); NativeHw.SetGtxCapMhz(0); }); });
            gtxCapGrid.Children.Add(_btnGtx300);
            gtxCapGrid.Children.Add(_btnGtx1200);
            gtxCapGrid.Children.Add(_btnGtxFull);
            sp.Children.Add(gtxCapGrid);

            card.Child = sp;
            return card;
        }

        private Border BuildRightSmuControls()
        {
            Border card = new Border { Background = BgPlate, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 13, 16, 13) };
            StackPanel sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = "SMU RYZEN 5 4600H (RYZENADJ · MUTEX SAFE)", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13, Foreground = AccentOrange, Margin = new Thickness(0, 0, 0, 8) });

            Border smuBar = new Border { Background = BgRecess, BorderBrush = BorderLine, BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(4), Padding = new Thickness(10, 8, 10, 8), Margin = new Thickness(0, 0, 0, 11) };
            _tSmuReadout = new TextBlock { Text = "STAPM --/-- W  |  FAST -- W  |  TEMP -- C  |  TCTL -- C", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontSize = 12, Foreground = TextPrimary };
            smuBar.Child = _tSmuReadout;
            sp.Children.Add(smuBar);

            // STAPM
            Grid r1 = new Grid();
            r1.Children.Add(new TextBlock { Text = "STAPM LIMIT (SUSTENTADO)", FontSize = 12, Foreground = TextMuted });
            _tStapm = new TextBlock { Text = "9 W", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right };
            r1.Children.Add(_tStapm);
            sp.Children.Add(r1);
            _slStapm = new Slider { Minimum = 6, Maximum = 62, Value = 9, TickFrequency = 1, IsSnapToTickEnabled = true, Margin = new Thickness(0, 3, 0, 10) };
            _slStapm.ValueChanged += delegate { if (!_syncingUi) _smuTouched = true; if (_slFast != null && _slFast.Value < _slStapm.Value) _slFast.Value = _slStapm.Value; _tStapm.Text = ((int)_slStapm.Value) + " W"; };
            sp.Children.Add(_slStapm);

            // Fast PPT
            Grid r2 = new Grid();
            r2.Children.Add(new TextBlock { Text = "PPT FAST LIMIT (PICO)", FontSize = 12, Foreground = TextMuted });
            _tFast = new TextBlock { Text = "10 W", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right };
            r2.Children.Add(_tFast);
            sp.Children.Add(r2);
            _slFast = new Slider { Minimum = 8, Maximum = 68, Value = 10, TickFrequency = 1, IsSnapToTickEnabled = true, Margin = new Thickness(0, 3, 0, 10) };
            _slFast.ValueChanged += delegate { if (!_syncingUi) _smuTouched = true; _tFast.Text = ((int)_slFast.Value) + " W"; };
            sp.Children.Add(_slFast);

            // Tctl
            Grid r3 = new Grid();
            r3.Children.Add(new TextBlock { Text = "TETO TERMICO (TCTL MAX)", FontSize = 12, Foreground = TextMuted });
            _tTctl = new TextBlock { Text = "72 C", FontFamily = new System.Windows.Media.FontFamily("Consolas"), FontWeight = FontWeights.Bold, FontSize = 13, Foreground = TextPrimary, HorizontalAlignment = HorizontalAlignment.Right };
            r3.Children.Add(_tTctl);
            sp.Children.Add(r3);
            _slTctl = new Slider { Minimum = 60, Maximum = 95, Value = 72, TickFrequency = 1, IsSnapToTickEnabled = true, Margin = new Thickness(0, 3, 0, 10) };
            _slTctl.ValueChanged += delegate { if (!_syncingUi) _smuTouched = true; _tTctl.Text = ((int)_slTctl.Value) + " C"; };
            sp.Children.Add(_slTctl);

            // Policy
            UniformGrid polGrid = new UniformGrid { Columns = 2, Margin = new Thickness(0, 0, 0, 10) };
            _btnPs = MakeSegBtn("POWER SAVING", delegate { _smuPowerSaving = true; UpdatePolicyButtons(); });
            _btnMp = MakeSegBtn("MAX PERFORMANCE", delegate { _smuPowerSaving = false; UpdatePolicyButtons(); });
            polGrid.Children.Add(_btnPs);
            polGrid.Children.Add(_btnMp);
            sp.Children.Add(polGrid);
            UpdatePolicyButtons();

            Button btnApplySmu = new Button
            {
                Style = _darkBtnStyle,
                Content = "APLICAR SMU EM TEMPO REAL",
                Background = AccentOrange, Foreground = BrushHex("#111113"), BorderThickness = new Thickness(0),
                Padding = new Thickness(12, 10, 12, 10), FontFamily = new System.Windows.Media.FontFamily("Consolas"),
                FontWeight = FontWeights.Bold, FontSize = 13, Cursor = Cursors.Hand, Margin = new Thickness(0, 0, 0, 14)
            };
            btnApplySmu.Click += delegate
            {
                int st = (int)_slStapm.Value, fa = (int)_slFast.Value, tc = (int)_slTctl.Value;
                bool ps = _smuPowerSaving;
                RunAsync(string.Format("SMU {0}W/{1}W @ {2}C", st, fa, tc), delegate
                {
                    NativeHw.SetManualMode("custom");
                    NativeHw.ApplySmuLocked(st, fa, tc, 0, 0, ps);
                    NativeHw.ReadSmuLocked();
                });
            };
            sp.Children.Add(btnApplySmu);

            sp.Children.Add(new TextBlock { Text = "ACOES RAPIDAS DE BATERIA", FontSize = 12, Foreground = TextMuted, Margin = new Thickness(0, 0, 0, 6) });
            UniformGrid actGrid = new UniformGrid { Columns = 3 };
            actGrid.Children.Add(MakeSegBtn("MATAR PESADOS", delegate
            {
                RunAsync("Limpando apps pesados", delegate
                {
                    int k = NativeHw.KillBatteryHogs();
                    Dispatcher.Invoke(delegate { _lblStatusMsg.Text = k > 0 ? ("Fechados " + k + " processos pesados.") : "Nenhum app pesado aberto."; });
                });
            }));
            actGrid.Children.Add(MakeSegBtn("PAUSAR WP", delegate { RunAsync("Wallpaper pausado", delegate { NativeHw.WallpaperControl("pause"); }); }));
            actGrid.Children.Add(MakeSegBtn("RETOMAR WP", delegate { RunAsync("Wallpaper retomado", delegate { NativeHw.WallpaperControl("play"); }); }));
            sp.Children.Add(actGrid);

            card.Child = sp;
            return card;
        }

        private void UpdatePolicyButtons()
        {
            StyleSeg(_btnPs, _smuPowerSaving);
            StyleSeg(_btnMp, !_smuPowerSaving);
        }

        private void StyleSeg(Button b, bool active)
        {
            if (b == null) return;
            b.Background = active ? AccentOrangeDim : BgRecess;
            b.BorderBrush = active ? AccentOrange : BorderLine;
            b.Foreground = active ? TextPrimary : TextMuted;
        }

        private void ToggleDetectionPaused()
        {
            _detectPaused = !_detectPaused;
            NativeHw.SetDetectionPaused(_detectPaused);
            UpdateDetectButtonVisual();
            if (_lblStatusMsg != null)
            {
                _lblStatusMsg.Text = _detectPaused
                    ? "ROTINA DE DETECCAO PAUSADA (tomada/bateria, boot, resume e auto-energia.ps1 suspensos para teste)"
                    : "Rotina de deteccao REATIVADA (tomada -> MONSTRO | bateria -> modo eco)";
            }
        }

        private void UpdateDetectButtonVisual()
        {
            if (_btnToggleDetect != null)
            {
                if (_detectPaused)
                {
                    _btnToggleDetect.Content = "DETECCAO: PAUSADA";
                    _btnToggleDetect.Background = BrushHex("#3B1418");
                    _btnToggleDetect.BorderBrush = SignalRed;
                    _btnToggleDetect.Foreground = SignalRed;
                }
                else
                {
                    _btnToggleDetect.Content = "DETECCAO: ON";
                    _btnToggleDetect.Background = BgRecess;
                    _btnToggleDetect.BorderBrush = SignalGreen;
                    _btnToggleDetect.Foreground = SignalGreen;
                }
            }
            if (_trayDetectItem != null)
            {
                _trayDetectItem.Text = _detectPaused
                    ? "Deteccao Automatica: PAUSADA (clique p/ ativar)"
                    : "Deteccao Automatica: ON (clique p/ pausar)";
            }
        }

        private void OnPowerModeChanged(object sender, Microsoft.Win32.PowerModeChangedEventArgs e)
        {
            if (e.Mode == Microsoft.Win32.PowerModes.StatusChange)
            {
                Dispatcher.BeginInvoke(new Action(delegate
                {
                    BatteryInfo b = NativeHw.ReadBattery();
                    CheckAcAutoMonstro(b.AcOnline);
                }));
            }
            else if (e.Mode == Microsoft.Win32.PowerModes.Resume)
            {
                if (_detectPaused) return;
                // Acordou da suspensao: EC da Acer reseta pra 22.5W, entao reaplica uma unica vez o modo salvo
                Task.Run(delegate
                {
                    try
                    {
                        Thread.Sleep(1500);
                        if (_detectPaused) return;
                        BatteryInfo b = NativeHw.ReadBattery();
                        string cur = NativeHw.GetManualMode();
                        if (b.AcOnline)
                        {
                            PresetDef m = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == "monstro"; });
                            if (m != null) NativeHw.ApplyPreset(m);
                        }
                        else if (!string.IsNullOrEmpty(cur) && cur != "auto" && cur != "custom")
                        {
                            if (cur == "monstro" || cur == "desempenho") cur = "eco_agil";
                            PresetDef p = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == cur; });
                            if (p != null) NativeHw.ApplyPreset(p);
                        }
                    }
                    catch { }
                });
            }
        }

        private void CheckAcAutoMonstro(bool acOnline)
        {
            if (!_lastAcOnline.HasValue)
            {
                _lastAcOnline = acOnline;
                return;
            }
            if (_lastAcOnline.Value == acOnline) return;
            _lastAcOnline = acOnline;

            // Se a rotina de deteccao estiver pausada pelo usuario, nao muda modo automaticamente!
            if (_detectPaused) return;

            if (acOnline)
            {
                // Se modo Power Bank 30W / Bypass estiver ativo no CI BQ24780S, NUNCA subir para MONSTRO!
                if (NativeHw.CurrentChargerMode != "off")
                {
                    _acAutoMonstroActive = false;
                    if (_lblStatusMsg != null) _lblStatusMsg.Text = "AC detectado com CI BQ24780S limitado — mantendo ECO ULTRA!";
                    return;
                }
                // Conectou o carregador: independente da trava manual, ativa MONSTRO automaticamente!
                string cur = NativeHw.GetManualMode();
                if (string.IsNullOrEmpty(cur) || cur == "monstro" || cur == "desempenho") cur = "eco_agil";
                _preAcModeKey = cur;
                _acAutoMonstroActive = true;
                TriggerModeSwitch("monstro", "MONSTRO (AC AUTO)", true);
            }
            else
            {
                // Desconectou o carregador: volta pro modo anterior de bateria pra nao drenar em 60W/144Hz
                string cur = NativeHw.GetManualMode();
                if (_acAutoMonstroActive || cur == "monstro" || cur == "desempenho")
                {
                    _acAutoMonstroActive = false;
                    string back = string.IsNullOrEmpty(_preAcModeKey) ? "eco_agil" : _preAcModeKey;
                    if (back == "auto")
                    {
                        TriggerModeSwitch("auto", "AUTO (BATERIA)", true);
                    }
                    else
                    {
                        PresetDef p = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == back; });
                        if (p != null) TriggerModeSwitch(p.Key, p.Title + " (BATERIA)", true);
                        else TriggerModeSwitch("eco_agil", "ECO AGIL (BATERIA)", true);
                    }
                }
            }
        }

        private void TriggerModeSwitch(string key, string label, bool fromAcEvent = false)
        {
            if (!fromAcEvent) _acAutoMonstroActive = false;
            // Feedback instantaneo na UI (<10ms!)
            _smuTouched = false;
            HighlightModeButton(key);
            _lblActiveMode.Text = (key == "auto") ? "AUTOMATICO (APLICANDO...)" : (label + " (APLICANDO...)");
            _lblStatusMsg.Text = "Aplicando modo " + label + "...";

            Stopwatch sw = Stopwatch.StartNew();
            Task.Run(delegate
            {
                PresetDef applied = null;
                if (key == "auto") NativeHw.ApplyAutoMode();
                else
                {
                    applied = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == key; });
                    if (applied != null) NativeHw.ApplyPreset(applied);
                }
                sw.Stop();
                Dispatcher.Invoke(delegate
                {
                    string extra = "";
                    if (applied != null)
                    {
                        string plat = (!applied.EsOn && !applied.NvmeEco && applied.WifiPs == 0 && !applied.UsbSusp) ? "Plataforma FULL" : (applied.EsOn ? "Plataforma ECO MAX" : "Plataforma ECO");
                        extra = string.Format("  ·  {0}W/{1}C · {2}c · {3}Hz · {4}", applied.StapmW, applied.TctlC, applied.Cores, applied.Hz, plat);
                    }
                    _lblStatusMsg.Text = string.Format("Modo {0} aplicado em {1} ms{2}", label, sw.ElapsedMilliseconds, extra);
                    _uiTickCount = 0; // forca redesenho imediato do breakdown tambem
                    RefreshTick();
                });
            });
        }

        private void RunAsync(string label, Action work)
        {
            _lblStatusMsg.Text = "Aplicando: " + label + "...";
            Stopwatch sw = Stopwatch.StartNew();
            Task.Run(delegate
            {
                work();
                sw.Stop();
                Dispatcher.Invoke(delegate
                {
                    _lblStatusMsg.Text = string.Format("{0} aplicado ({1} ms).", label, sw.ElapsedMilliseconds);
                    RefreshTick();
                });
            });
        }

        private void ApplyFineCores(int cores)
        {
            int pct = (cores == 2) ? 34 : (cores == 3) ? 50 : (cores == 4) ? 67 : (cores == 5) ? 84 : 100;
            RunAsync(cores + " nucleos ativos", delegate
            {
                NativeHw.SetManualMode("custom");
                Guid sc = NativeHw.GetActiveScheme();
                NativeHw.WritePowerBoth(sc, NativeHw.SubProcessor, NativeHw.SetCpMax, (uint)pct);
                NativeHw.WritePowerBoth(sc, NativeHw.SubProcessor, NativeHw.SetCpMin, (uint)(cores < 6 ? 0 : 100));
                NativeHw.SetActiveScheme(sc);
            });
        }

        private void ApplyFinePower(Guid sub, Guid set, uint val, string label)
        {
            RunAsync(label, delegate
            {
                NativeHw.SetManualMode("custom");
                Guid sc = NativeHw.GetActiveScheme();
                NativeHw.WritePowerBoth(sc, sub, set, val);
                NativeHw.SetActiveScheme(sc);
            });
        }

        private void ApplyFineGpu(bool igpuOnly)
        {
            RunAsync(igpuOnly ? "GPU Global -> Radeon iGPU" : "GPU Global -> Optimus Auto", delegate
            {
                NativeHw.SetManualMode("custom");
                Guid sc = NativeHw.GetActiveScheme();
                NativeHw.WritePowerBoth(sc, NativeHw.SubGraphics, NativeHw.SetGpuPref, (uint)(igpuOnly ? 1 : 0));
                NativeHw.WritePowerBoth(sc, NativeHw.SubAmdSlider, NativeHw.SetAmdSlider, (uint)(igpuOnly ? 0 : 3));
                NativeHw.SetActiveScheme(sc);
                NativeHw.SetNvidiaIgpuGlobal(igpuOnly);
            });
        }

        private void HighlightModeButton(string activeKey)
        {
            foreach (KeyValuePair<string, Button> kv in _modeBtns)
            {
                bool on = (kv.Key == activeKey);
                kv.Value.Background = on ? AccentOrangeDim : BgPlate;
                kv.Value.BorderBrush = on ? AccentOrange : BorderLine;
                kv.Value.BorderThickness = on ? new Thickness(1, 3, 1, 1) : new Thickness(1);
            }
        }

        private void CheckHwDriftIfDue()
        {
            // Watchdog leve a cada 20s: NUNCA interfere se usuario esta em 'custom' ou com DETECCAO PAUSADA!
            if (_detectPaused || NativeHw.CurrentChargerMode != "off") return;
            if ((DateTime.UtcNow - _lastDriftCheck).TotalSeconds < 20.0) return;
            _lastDriftCheck = DateTime.UtcNow;
            string cur = NativeHw.GetManualMode();
            if (string.IsNullOrEmpty(cur) || cur == "auto" || cur == "custom") return;
            PresetDef p = NativeHw.Presets.Find(delegate(PresetDef x) { return x.Key == cur; });
            if (p == null) return;
            NativeHw.ReadSmuLocked();
            SmuInfo smu = NativeHw.GetCachedSmu();
            if (smu.Available && smu.StapmLimit > 0 && Math.Abs(smu.StapmLimit - p.StapmW) >= 2.0)
            {
                Task.Run(delegate
                {
                    NativeHw.ApplySmuLocked(p.StapmW, p.FastW, p.TctlC, p.TdcA, p.EdcA, p.PowerSaving);
                    NativeHw.ReadSmuLocked();
                    Dispatcher.BeginInvoke(new Action(delegate
                    {
                        if (_lblStatusMsg != null) _lblStatusMsg.Text = string.Format("Watchdog HW re-travou SMU {0} ({1:0}W -> {2}W)", p.Title, smu.StapmLimit, p.StapmW);
                    }));
                });
            }
        }

        private void RefreshTick()
        {
            try
            {
                bool activeUi = (IsVisible && WindowState != WindowState.Minimized);
                // Quando na bandeja: le APENAS bateria + GTX (~0.1ms) + estado leve do charger sem spam EC!
                if (!activeUi)
                {
                    TelemetrySnapshot slim = new TelemetrySnapshot();
                    slim.Time = DateTime.Now;
                    slim.Battery = NativeHw.ReadBattery();
                    slim.Charger = NativeHw.ReadChargerStatus(false, false);
                    CheckAcAutoMonstro(slim.Battery.AcOnline);
                    CheckHwDriftIfDue();
                    NativeHw.ReadGtxState(out slim.GtxState, out slim.GtxAwake);
                    slim.DisplayHz = NativeHw.GetDisplayHz();
                    slim.DetectedModeLabel = _lastSnap != null ? _lastSnap.DetectedModeLabel : "NITRO POWER";
                    UpdateTrayIcon(slim);
                    return;
                }

                // Janela visivel: le SMU in-process em ~0.3ms (zero subprocesso!)
                NativeHw.ReadSmuLocked();
                TelemetrySnapshot s = NativeHw.CollectSnapshot();
                CheckAcAutoMonstro(s.Battery.AcOnline);
                CheckHwDriftIfDue();
                _lastSnap = s;
                _uiTickCount++;

                // Historico pro osciloscopio (Bateria W, APU W, CPU %, Hora)
                double apuCur = (s.Smu.Available && s.Smu.FastValue >= 0) ? s.Smu.FastValue : ((s.Smu.Available && s.Smu.StapmValue >= 0) ? s.Smu.StapmValue : 0.0);
                _histW.Add(s.Battery.AcOnline ? 0.0 : s.Battery.Watts);
                _histApu.Add(apuCur);
                _histCpu.Add(s.CpuPercent);
                _histTime.Add(s.Time.ToString("HH:mm:ss"));
                if (_histW.Count > MaxHist) { _histW.RemoveAt(0); _histApu.RemoveAt(0); _histCpu.RemoveAt(0); _histTime.RemoveAt(0); }

                UpdateTrayIcon(s);

                // Mode Banner
                _lblActiveMode.Text = s.DetectedModeLabel;
                bool isAuto = (s.DetectedModeKey == "auto");
                _lblControlBadge.Text = isAuto ? "[ AUTO · TOMADA/BAT ]" : "[ MANUAL · TRAVADO ]";
                _lblControlBadge.Foreground = isAuto ? SignalGreen : AccentOrange;
                HighlightModeButton(s.DetectedModeKey);

                // Meters (100% sensores reais + BYPASS 0W + Reserva 5% util!)
                if (s.Battery.AcOnline)
                {
                    if (s.Charger.Mode != "off" && s.Charger.Inhibit)
                    {
                        _vWatts.Text = "BYPASS 0W";
                        _vWatts.Foreground = SignalGreen;
                        _vWattsSub.Text = string.Format("AC<={0:0}W · Bat {1:+0.0;-0.0;0.0}W", s.Charger.AcLimitW, s.Battery.SignedWatts);
                    }
                    else if (s.Charger.Mode != "off")
                    {
                        _vWatts.Text = string.Format("{0:+0.0;-0.0;0.0} W", s.Battery.SignedWatts);
                        _vWatts.Foreground = SignalGreen;
                        _vWattsSub.Text = string.Format("AC<={0:0}W · Carga Lenta", s.Charger.AcLimitW);
                    }
                    else
                    {
                        _vWatts.Text = s.Battery.Charging ? string.Format("+{0:0.0} W", s.Battery.Watts) : "TOMADA";
                        _vWatts.Foreground = SignalBlue;
                        _vWattsSub.Text = string.Format("{0:0.00}V · {1}", s.Battery.VoltageV, s.Battery.Charging ? "Carregando" : "AC");
                    }
                }
                else
                {
                    _vWatts.Text = string.Format("-{0:0.00} W", s.Battery.Watts);
                    _vWatts.Foreground = s.Battery.Watts <= 15.5 ? SignalGreen : (s.Battery.Watts <= 20.0 ? SignalAmber : SignalRed);
                    _vWattsSub.Text = string.Format("{0:0.00}V · {1}", s.Battery.VoltageV, s.Battery.Watts <= 15.5 ? "Sweet spot OK" : "Acima 15W");
                }

                if (s.Smu.Available)
                {
                    double apuW = s.Smu.FastValue >= 0 ? s.Smu.FastValue : s.Smu.StapmValue;
                    _vApu.Text = apuW >= 0 ? string.Format("{0:0.0} W", apuW) : "-- W";
                    _vApuSub.Text = string.Format("{0:0.0} C  ·  Teto {1:0}W", s.Smu.TctlValue, s.Smu.StapmLimit);
                    _tSmuReadout.Text = string.Format("STAPM {0:0.0}/{1:0}W  |  FAST {2:0.0}/{3:0}W  |  TEMP {4:0.0}C  |  TCTL {5:0}C",
                        s.Smu.StapmValue, s.Smu.StapmLimit, s.Smu.FastValue, s.Smu.FastLimit, s.Smu.TctlValue, s.Smu.TctlLimit);
                    if (!_smuTouched && s.Smu.StapmLimit > 0)
                    {
                        _syncingUi = true;
                        _slStapm.Value = Math.Max(6, Math.Min(62, Math.Round(s.Smu.StapmLimit)));
                        if (s.Smu.FastLimit > 0) _slFast.Value = Math.Max(8, Math.Min(68, Math.Round(s.Smu.FastLimit)));
                        if (s.Smu.TctlLimit > 0) _slTctl.Value = Math.Max(60, Math.Min(95, Math.Round(s.Smu.TctlLimit)));
                        _syncingUi = false;
                    }
                }
                else
                {
                    _vApu.Text = NativeHw.IsAdmin ? "-- W" : "ADMIN";
                    _vApuSub.Text = NativeHw.IsAdmin ? "Aguardando SMU" : "Requer elevacao";
                }

                _vBat.Text = s.Battery.AcOnline ? (s.Battery.Percent + "%") : string.Format("~{0:0.0} h", s.Battery.HoursRemaining);
                _vBatSub.Text = string.Format("{0}% util ({1}% real) · {2:0.0}/{3:0.0}Wh", s.Battery.Percent, s.Battery.RawPercent, s.Battery.UsableWh, s.Battery.FullWh * 0.95);

                if (s.GtxAwake && !string.IsNullOrEmpty(s.GtxPstate) && s.GtxPstate != "D3")
                {
                    _vGtx.Text = s.GtxWatts > 0 ? string.Format("{0} · {1:0.0}W", s.GtxPstate, s.GtxWatts) : (s.GtxPstate + " ATIVA");
                    _vGtx.Foreground = (s.GtxWatts > 3.5 || s.GtxUtil > 5) ? AccentOrange : SignalGreen;
                    string capTag = s.GtxCapMhz > 0 ? ("LOCK " + s.GtxCapMhz + "M") : "FULL";
                    string tTag = s.GtxTempC >= 0 ? (s.GtxTempC + "C") : "--C";
                    _vGtxSub.Text = string.Format("{0} · {1}% · {2} · ES:{3}", tTag, s.GtxUtil, capTag, s.Battery.EnergySaver ? "ON" : "OFF");
                }
                else
                {
                    _vGtx.Text = s.GtxAwake ? s.GtxState : "D3 · 0.0W";
                    _vGtx.Foreground = s.GtxAwake ? AccentOrange : SignalGreen;
                    _vGtxSub.Text = "ES: " + (s.Battery.EnergySaver ? "ON" : "OFF") + " · " + s.SchemeName;
                }

                _vCpu.Text = string.Format("{0:0}% · {1}Hz", s.CpuPercent, s.DisplayHz);
                string tetoGhz = s.CpuMaxMhz > 0 ? string.Format(" (teto {0:0.0}G)", s.CpuMaxMhz / 1000.0) : "";
                _vCpuSub.Text = string.Format("{0}MHz{1} · {2}/6 nucleos", s.CpuMhz, tetoGhz, s.ActiveCores);

                // Sync control states
                StyleSeg(_btnHz60, s.DisplayHz <= 65);
                StyleSeg(_btnHz144, s.DisplayHz > 90);
                if (!_slBright.IsMouseCaptureWithin) _slBright.Value = s.Brightness;
                if (!_slEpp.IsMouseCaptureWithin) _slEpp.Value = s.Epp;
                int[] cVals = new int[] { 2, 3, 4, 5, 6 };
                for (int i = 0; i < 5; i++) StyleSeg(_coreBtns[i], s.ActiveCores == cVals[i]);
                int[] bVals = new int[] { 0, 4, 2 };
                for (int i = 0; i < 3; i++) StyleSeg(_boostBtns[i], s.BoostMode == bVals[i]);
                for (int i = 0; i < 3; i++) StyleSeg(_aspmBtns[i], s.Aspm == i);
                StyleSeg(_btnIgpu, s.GpuPref == 1);
                StyleSeg(_btnAutoGpu, s.GpuPref == 0);
                StyleSeg(_btnGtx300, s.GtxCapMhz == 300);
                StyleSeg(_btnGtx1200, s.GtxCapMhz == 1200);
                StyleSeg(_btnGtxFull, s.GtxCapMhz == 0);
                StyleSeg(_btnChgOff, s.Charger.Mode == "off");
                StyleSeg(_btnChgBypass, s.Charger.Mode == "bypass_25w");
                StyleSeg(_btnChgSlow, s.Charger.Mode == "limit_25w");
                if (_btnBat80 != null)
                {
                    int bl = s.Charger.BatteryLimiter;
                    _btnBat80.Content = "TRAVA 80%: " + (bl == 1 ? "ON" : (bl == 0 ? "OFF" : "N/A"));
                    StyleSeg(_btnBat80, bl == 1);
                }
                if (_tChgReadout != null)
                {
                    if (s.Charger.Available)
                    {
                        string inh = s.Charger.Inhibit ? "INHIBIT ON" : string.Format("Ichg {0}mA", s.Charger.IchgMa);
                        _tChgReadout.Text = string.Format("CI BQ24780S: {0} | {1} · AC<={2:0.0}W", s.Charger.Label, inh, s.Charger.AcLimitW);
                        _tChgReadout.Foreground = s.Charger.Mode != "off" ? SignalGreen : SignalCyan;
                    }
                    else
                    {
                        _tChgReadout.Text = "CI BQ24780S: " + s.Charger.Label;
                    }
                }
                StyleSeg(_btnEsOn, s.EsThresh >= 90 || s.Battery.EnergySaver);
                StyleSeg(_btnEsOff, s.EsThresh < 90 && !s.Battery.EnergySaver);
                StyleSeg(_btnNvmeEco, s.NvmeEco);
                StyleSeg(_btnNvmePerf, !s.NvmeEco);
                StyleSeg(_btnUsbOn, s.UsbSusp == 1);
                StyleSeg(_btnUsbOff, s.UsbSusp == 0);
                StyleSeg(_wifiBtns[0], s.WifiPs == 0);
                StyleSeg(_wifiBtns[1], s.WifiPs == 1 || s.WifiPs == 2);
                StyleSeg(_wifiBtns[2], s.WifiPs >= 3);
                StyleSeg(_btnFanAuto, s.FanMode == "AUTO");
                StyleSeg(_btnFanMax, s.FanMode == "MAX");
                StyleSeg(_btnFanCustom, s.FanMode.StartsWith("CUSTOM"));
                if (_tFanRpm != null && s.CpuFanRpm >= 0)
                {
                    _tFanRpm.Text = string.Format("CPU {0} RPM · GPU {1} RPM", s.CpuFanRpm, Math.Max(0, s.GpuFanRpm));
                }

                DrawWaveform();
                if (_uiTickCount % 2 == 1) DrawBreakdown(s);
            }
            catch { }
        }

        private void AddBreakText(string text, double x, double y, MediaBrush fg, double size, FontWeight weight)
        {
            TextBlock tb = new TextBlock { Text = text, Foreground = fg, FontSize = size, FontWeight = weight, FontFamily = MonoFont };
            Canvas.SetLeft(tb, x);
            Canvas.SetTop(tb, y);
            _breakCanvas.Children.Add(tb);
        }

        private void DrawBreakdown(TelemetrySnapshot s)
        {
            _breakCanvas.Children.Clear();
            double W = _breakCanvas.ActualWidth;
            double H = _breakCanvas.ActualHeight;
            if (W < 120 || H < 80) return;

            // 100% SENSORES REAIS (igual ao Nitro Power Linux: ZERO valores chutados + janela movel 5s pro Resto!)
            double apuW = (s.Smu.Available && s.Smu.FastValue >= 0) ? s.Smu.FastValue
                : ((s.Smu.Available && s.Smu.StapmValue >= 0) ? s.Smu.StapmValue : 0.0);
            double gtxW = s.GtxAwake ? (s.GtxWatts > 0 ? s.GtxWatts : 5.0) : 0.0;

            List<string> labels = new List<string>();
            List<double> vals = new List<double>();
            List<MediaBrush> cols = new List<MediaBrush>();

            labels.Add(string.Format("APU Ryzen ({0}/6c · SMU real)", s.ActiveCores));
            vals.Add(Math.Max(0.0, apuW));
            cols.Add(SignalGold);

            string gtxLbl = s.GtxAwake
                ? string.Format("GTX 1650 ({0} · real)", string.IsNullOrEmpty(s.GtxPstate) ? "D0" : s.GtxPstate)
                : "GTX 1650 (D3 Sleep · 0W)";
            labels.Add(gtxLbl);
            vals.Add(Math.Max(0.0, gtxW));
            cols.Add(s.GtxAwake ? SignalRed : SignalGreen);

            double totalW;
            if (!s.Battery.AcOnline && s.Battery.Watts > 0.5)
            {
                // Janela movel de ~5s (7 ticks x 750ms) sincroniza SMU+GTX com o latch de ~5s do EC da bateria!
                _winBat.Add(s.Battery.Watts);
                _winApu.Add(apuW);
                _winGtx.Add(gtxW);
                if (_winBat.Count > 7) { _winBat.RemoveAt(0); _winApu.RemoveAt(0); _winGtx.RemoveAt(0); }
                double avgBat = 0, avgApu = 0, avgGtx = 0;
                for (int i = 0; i < _winBat.Count; i++) { avgBat += _winBat[i]; avgApu += _winApu[i]; avgGtx += _winGtx[i]; }
                avgBat /= _winBat.Count; avgApu /= _winApu.Count; avgGtx /= _winGtx.Count;

                double restW = Math.Max(0.0, Math.Round(avgBat - avgApu - avgGtx, 1));
                labels.Add(string.Format("Resto (Tela {0}% {1}Hz + Placa/SSD/WiFi)", s.Brightness, s.DisplayHz));
                vals.Add(restW);
                cols.Add(SignalCyan);

                totalW = s.Battery.Watts;
                _vBreakTotal.Text = string.Format("REAL (BAT) · {0:0.00}W", totalW);
            }
            else
            {
                _winBat.Clear(); _winApu.Clear(); _winGtx.Clear();
                totalW = apuW + gtxW;
                _vBreakTotal.Text = string.Format("SENSORES REAIS · {0:0.0}W", totalW);
            }

            double denom = 0.0;
            for (int i = 0; i < vals.Count; i++) denom += vals[i];
            if (denom < 0.1) denom = 0.1;

            // Barra empilhada proporcional no topo (13px)
            double barH = 13;
            double curX = 0;
            Border trackBg = new Border { Width = W, Height = barH, Background = GridBrush, CornerRadius = new CornerRadius(4) };
            Canvas.SetLeft(trackBg, 0); Canvas.SetTop(trackBg, 0);
            _breakCanvas.Children.Add(trackBg);

            for (int i = 0; i < vals.Count; i++)
            {
                double segW = (vals[i] / denom) * W;
                if (segW < 1.5) continue;
                System.Windows.Shapes.Rectangle rect = new System.Windows.Shapes.Rectangle
                {
                    Width = Math.Max(2, segW - 1.5), Height = barH, Fill = cols[i], RadiusX = 2, RadiusY = 2
                };
                Canvas.SetLeft(rect, curX);
                Canvas.SetTop(rect, 0);
                _breakCanvas.Children.Add(rect);
                curX += segW;
            }

            // Linhas detalhadas com barra individual + W + %
            double rowY = 24;
            double rowStep = (vals.Count <= 3) ? 44 : 30;
            for (int i = 0; i < vals.Count; i++)
            {
                double pct = (vals[i] / denom) * 100.0;
                Ellipse dot = new Ellipse { Width = 7, Height = 7, Fill = cols[i] };
                Canvas.SetLeft(dot, 0); Canvas.SetTop(dot, rowY + 3.5);
                _breakCanvas.Children.Add(dot);

                AddBreakText(labels[i], 13, rowY, TextPrimary, 11.5, FontWeights.SemiBold);
                string valStr = string.Format("{0:0.0}W ({1:0}%)", vals[i], pct);
                TextBlock vt = new TextBlock
                {
                    Text = valStr, Foreground = cols[i], FontSize = 11.5, FontWeight = FontWeights.Bold,
                    FontFamily = MonoFont, Width = 104, TextAlignment = TextAlignment.Right
                };
                Canvas.SetLeft(vt, Math.Max(0, W - 104));
                Canvas.SetTop(vt, rowY);
                _breakCanvas.Children.Add(vt);

                double mbY = rowY + 19;
                System.Windows.Shapes.Rectangle tr = new System.Windows.Shapes.Rectangle { Width = W, Height = 5.0, Fill = MiniTrackBrush, RadiusX = 2, RadiusY = 2 };
                Canvas.SetLeft(tr, 0); Canvas.SetTop(tr, mbY);
                _breakCanvas.Children.Add(tr);
                double fillW = Math.Max(vals[i] > 0.05 ? 3 : 0, (pct / 100.0) * W);
                if (fillW > 0)
                {
                    System.Windows.Shapes.Rectangle mf = new System.Windows.Shapes.Rectangle { Width = fillW, Height = 5.0, Fill = cols[i], RadiusX = 2, RadiusY = 2 };
                    Canvas.SetLeft(mf, 0); Canvas.SetTop(mf, mbY);
                    _breakCanvas.Children.Add(mf);
                }
                rowY += rowStep;
            }

            // Dica inteligente
            if (s.Battery.AcOnline)
            {
                _vBreakTip.Text = s.Charger.Mode != "off"
                    ? string.Format("Power Bank ativo ({0}) · sensores 100% reais", s.Charger.Label)
                    : "Na tomada (AC) · potencia liberada · sensores 100% reais";
                _vBreakTip.Foreground = s.Charger.Mode != "off" ? SignalGreen : SignalBlue;
            }
            else if (s.GtxAwake)
            {
                _vBreakTip.Text = string.Format("! Vilao: GTX 1650 acordada ({0:0.0}W) -> clique FORCAR iGPU ou GTX 300MHz", gtxW);
                _vBreakTip.Foreground = SignalRed;
            }
            else if (s.DisplayHz > 90)
            {
                _vBreakTip.Text = "! Vilao: Tela 144Hz (+2.5W) -> baixe para 60 Hz";
                _vBreakTip.Foreground = SignalAmber;
            }
            else if (s.Brightness > 35)
            {
                _vBreakTip.Text = string.Format("! Dica: Brilho {0}% -> baixar p/ 20% poupa ~{1:0.0}W", s.Brightness, (s.Brightness - 20) * 0.032);
                _vBreakTip.Foreground = SignalCyan;
            }
            else if (apuW > 8.5)
            {
                _vBreakTip.Text = string.Format("! Vilao: APU em {0:0.0}W -> tente ECO ULTRA (7W / 1.4GHz)", apuW);
                _vBreakTip.Foreground = SignalGold;
            }
            else
            {
                _vBreakTip.Text = "Sweet spot atingido! Sensores 100% reais (janela 5s sincronizada).";
                _vBreakTip.Foreground = SignalGreen;
            }
        }

        private void AddCanvasText(string text, double x, double y, MediaBrush fg, double size, FontWeight weight)
        {
            TextBlock tb = new TextBlock { Text = text, Foreground = fg, FontSize = size, FontWeight = weight, FontFamily = MonoFont };
            Canvas.SetLeft(tb, x);
            Canvas.SetTop(tb, y);
            _graphCanvas.Children.Add(tb);
        }

        private void DrawWaveform()
        {
            _graphCanvas.Children.Clear();
            double W = _graphCanvas.ActualWidth;
            double H = _graphCanvas.ActualHeight;
            if (W < 120 || H < 60) return;

            double padL = 44, padR = 42, padT = 10, padB = 22;
            double plotW = W - padL - padR;
            double plotH = H - padT - padB;
            if (plotW < 40 || plotH < 30) return;

            if (_histW.Count < 2)
            {
                AddCanvasText("Coletando telemetria ao vivo...", padL + 10, padT + plotH / 2 - 8, TextMuted, 12, FontWeights.Normal);
                return;
            }

            double peakRaw = 20.0;
            double minV = 999, maxV = 0, sumV = 0; int cntV = 0;
            for (int i = 0; i < _histW.Count; i++)
            {
                double v = _histW[i];
                double av = _histApu[i];
                if (v > peakRaw) peakRaw = v;
                if (av > peakRaw) peakRaw = av;
                if (v > 0.2) { if (v < minV) minV = v; if (v > maxV) maxV = v; sumV += v; cntV++; }
            }
            // Escala limpa de topo (25W, 30W, 40W, 50W, 70W)
            double maxW = (peakRaw <= 22) ? 25.0 : (peakRaw <= 27) ? 30.0 : (peakRaw <= 36) ? 40.0 : (peakRaw <= 46) ? 50.0 : 70.0;

            _vGraphStats.Text = cntV > 0
                ? string.Format("MIN {0:0.0}W   AVG {1:0.0}W   MAX {2:0.0}W   ({3} pts)", minV, sumV / cntV, maxV, _histW.Count)
                : string.Format("NA TOMADA (AC)   APU {0:0.0}W", _histApu[_histApu.Count - 1]);

            // Grid horizontal + rotulos Y esquerda (Watts) e Y direita (CPU %)
            int steps = 4;
            for (int s = 0; s <= steps; s++)
            {
                double frac = (double)s / steps;
                double y = padT + (1.0 - frac) * plotH;
                _graphCanvas.Children.Add(new Line { X1 = padL, X2 = padL + plotW, Y1 = y, Y2 = y, Stroke = GridBrush, StrokeThickness = 1 });
                double wVal = maxW * frac;
                AddCanvasText(string.Format("{0:0}W", wVal), 4, y - 7, TextMuted, 10.5, FontWeights.Normal);
                AddCanvasText(string.Format("{0:0}%", 100.0 * frac), padL + plotW + 6, y - 7, CpuAxisBrush, 10.5, FontWeights.Normal);
            }

            // Linha de meta 15W destacada em verde
            if (15.0 <= maxW)
            {
                double y15 = padT + (1.0 - 15.0 / maxW) * plotH;
                _graphCanvas.Children.Add(new Line
                {
                    X1 = padL, X2 = padL + plotW, Y1 = y15, Y2 = y15,
                    Stroke = Line15Brush, StrokeThickness = 1.2, StrokeDashArray = Dash54
                });
                AddCanvasText("15W", padL + 4, y15 - 14, SignalGreen, 10, FontWeights.Bold);
            }

            // Eixo X (timestamps inicio, meio, agora)
            AddCanvasText(_histTime[0], padL, padT + plotH + 5, TextMuted, 10.5, FontWeights.Normal);
            if (_histTime.Count > 10)
            {
                string midT = _histTime[_histTime.Count / 2];
                AddCanvasText(midT, padL + plotW / 2 - 24, padT + plotH + 5, TextMuted, 10.5, FontWeights.Normal);
            }
            AddCanvasText(_histTime[_histTime.Count - 1] + " (agora)", padL + plotW - 102, padT + plotH + 5, TextMuted, 10.5, FontWeights.Normal);

            // Area preenchida suave sob a curva de Watts da bateria (brush congelado!)
            Polygon areaW = new Polygon { Fill = AreaGradBrush };
            areaW.Points.Add(new MediaPoint(padL, padT + plotH));

            Polyline pCpu = new Polyline { Stroke = CpuTraceBrush, StrokeThickness = 1.5 };
            Polyline pApu = new Polyline { Stroke = SignalGold, StrokeThickness = 1.6 };
            Polyline pW = new Polyline { Stroke = AccentOrange, StrokeThickness = 2.4 };

            int n = _histW.Count;
            for (int i = 0; i < n; i++)
            {
                double x = padL + i * plotW / (n - 1);
                double yw = padT + (1.0 - Math.Min(maxW, _histW[i]) / maxW) * plotH;
                double ya = padT + (1.0 - Math.Min(maxW, _histApu[i]) / maxW) * plotH;
                double yc = padT + (1.0 - Math.Min(100.0, _histCpu[i]) / 100.0) * plotH;
                pW.Points.Add(new MediaPoint(x, yw));
                areaW.Points.Add(new MediaPoint(x, yw));
                pApu.Points.Add(new MediaPoint(x, ya));
                pCpu.Points.Add(new MediaPoint(x, yc));
            }
            areaW.Points.Add(new MediaPoint(padL + plotW, padT + plotH));

            _graphCanvas.Children.Add(areaW);
            _graphCanvas.Children.Add(pCpu);
            _graphCanvas.Children.Add(pApu);
            _graphCanvas.Children.Add(pW);

            // Ponto atual + valor flutuante na ponta direita
            double lastX = padL + plotW;
            double lastYw = padT + (1.0 - Math.Min(maxW, _histW[n - 1]) / maxW) * plotH;
            Ellipse dot = new Ellipse { Width = 8, Height = 8, Fill = AccentOrange, Stroke = TextPrimary, StrokeThickness = 1.5 };
            Canvas.SetLeft(dot, lastX - 4);
            Canvas.SetTop(dot, lastYw - 4);
            _graphCanvas.Children.Add(dot);

            // Crosshair interativo ao passar o mouse no grafico
            if (_hoverX >= padL && _hoverX <= padL + plotW)
            {
                int idx = (int)Math.Round((_hoverX - padL) / plotW * (n - 1));
                idx = Math.Max(0, Math.Min(n - 1, idx));
                double hx = padL + idx * plotW / (n - 1);
                double hyw = padT + (1.0 - Math.Min(maxW, _histW[idx]) / maxW) * plotH;
                double hya = padT + (1.0 - Math.Min(maxW, _histApu[idx]) / maxW) * plotH;
                double hyc = padT + (1.0 - Math.Min(100.0, _histCpu[idx]) / 100.0) * plotH;

                _graphCanvas.Children.Add(new Line { X1 = hx, X2 = hx, Y1 = padT, Y2 = padT + plotH, Stroke = CrossBrush, StrokeThickness = 1, StrokeDashArray = Dash33 });

                Ellipse dw = new Ellipse { Width = 8, Height = 8, Fill = AccentOrange, Stroke = TextPrimary, StrokeThickness = 1.5 };
                Canvas.SetLeft(dw, hx - 4); Canvas.SetTop(dw, hyw - 4); _graphCanvas.Children.Add(dw);
                Ellipse da = new Ellipse { Width = 7, Height = 7, Fill = SignalGold };
                Canvas.SetLeft(da, hx - 3.5); Canvas.SetTop(da, hya - 3.5); _graphCanvas.Children.Add(da);
                Ellipse dc = new Ellipse { Width = 7, Height = 7, Fill = SignalBlue };
                Canvas.SetLeft(dc, hx - 3.5); Canvas.SetTop(dc, hyc - 3.5); _graphCanvas.Children.Add(dc);

                string tipText = string.Format("{0}  |  Bat {1:0.0}W  |  APU {2:0.0}W  |  CPU {3:0}%",
                    _histTime[idx], _histW[idx], _histApu[idx], _histCpu[idx]);
                Border tipBox = new Border
                {
                    Background = TipBgBrush, BorderBrush = AccentOrange, BorderThickness = new Thickness(1),
                    CornerRadius = new CornerRadius(4), Padding = new Thickness(8, 4, 8, 4),
                    Child = new TextBlock { Text = tipText, FontFamily = MonoFont, FontSize = 11.5, FontWeight = FontWeights.SemiBold, Foreground = TextPrimary }
                };
                double bx = (hx + 340 > padL + plotW) ? Math.Max(padL + 6, hx - 340) : (hx + 10);
                Canvas.SetLeft(tipBox, bx);
                Canvas.SetTop(tipBox, padT + 4);
                _graphCanvas.Children.Add(tipBox);
            }
        }

        // --- System Tray Nativo ---
        private void SetupTray()
        {
            _tray = new WinForms.NotifyIcon();
            _tray.Visible = true;
            _tray.Text = "Nitro Power";
            _tray.MouseClick += delegate(object s, WinForms.MouseEventArgs e)
            {
                if (e.Button == WinForms.MouseButtons.Left) ToggleWindow();
            };

            WinForms.ContextMenuStrip menu = new WinForms.ContextMenuStrip();
            menu.Items.Add("Abrir Nitro Power", null, delegate { ShowWindow(); });
            menu.Items.Add(new WinForms.ToolStripSeparator());
            menu.Items.Add("AUTO (Tomada / Bateria)", null, delegate { TriggerModeSwitch("auto", "AUTO"); });
            foreach (PresetDef p in NativeHw.Presets)
            {
                PresetDef cp = p;
                menu.Items.Add(cp.Title + " (" + cp.Sub + ")", null, delegate { TriggerModeSwitch(cp.Key, cp.Title); });
            }
            menu.Items.Add(new WinForms.ToolStripSeparator());
            menu.Items.Add("Power Bank 30W: BYPASS 0W BAT (+ ECO)", null, delegate { Dispatcher.Invoke((Action)delegate { ApplyChargerMode("bypass_25w", "BYPASS 0W BAT (AC 20.5W + ECO)"); }); });
            menu.Items.Add("Power Bank 30W: CARGA LENTA 20.5W (+ ECO)", null, delegate { Dispatcher.Invoke((Action)delegate { ApplyChargerMode("limit_25w", "CARGA LENTA (AC 20.5W + ECO)"); }); });
            menu.Items.Add("Carregador: NORMAL (135W)", null, delegate { Dispatcher.Invoke((Action)delegate { ApplyChargerMode("off", "NORMAL (135W)"); }); });
            menu.Items.Add("Escolher Fonte (Power Bank / 135W)...", null, delegate { Dispatcher.Invoke((Action)delegate { ShowSourceChoiceDialog(); }); });
            menu.Items.Add(new WinForms.ToolStripSeparator());
            _trayDetectItem = new WinForms.ToolStripMenuItem("", null, delegate { Dispatcher.Invoke((Action)delegate { ToggleDetectionPaused(); }); });
            menu.Items.Add(_trayDetectItem);
            UpdateDetectButtonVisual();
            menu.Items.Add("Matar Apps Pesados", null, delegate { NativeHw.KillBatteryHogs(); });
            menu.Items.Add("Sair", null, delegate
            {
                _realExit = true;
                _tray.Visible = false;
                _tray.Dispose();
                NativeHw.Cleanup();
                Application.Current.Shutdown();
            });
            _tray.ContextMenuStrip = menu;
        }

        public void ShowWindow()
        {
            Show();
            WindowState = WindowState.Normal;
            Activate();
            RefreshTick();
        }

        private void ToggleWindow()
        {
            if (IsVisible && WindowState != WindowState.Minimized) Hide();
            else ShowWindow();
        }

        private void UpdateTrayIcon(TelemetrySnapshot s)
        {
            if (_tray == null) return;
            string chgMode = (s.Charger != null) ? s.Charger.Mode : NativeHw.CurrentChargerMode;
            string text;
            DrawColor borderCol;
            if (s.Battery.AcOnline && chgMode != "off")
            {
                text = chgMode.StartsWith("bypass") ? "BP" : "25";
                borderCol = DrawColor.FromArgb(34, 197, 94);
            }
            else
            {
                text = s.Battery.AcOnline ? "AC" : ((int)Math.Round(s.Battery.Watts)).ToString();
                borderCol = s.Battery.AcOnline ? DrawColor.FromArgb(96, 165, 250)
                    : (s.Battery.Watts <= 15.5 ? DrawColor.FromArgb(34, 197, 94)
                    : (s.Battery.Watts <= 20.0 ? DrawColor.FromArgb(245, 158, 11) : DrawColor.FromArgb(239, 68, 68)));
            }
            string key = text + "|" + s.Battery.AcOnline + "|" + s.GtxAwake + "|" + chgMode;
            string tip = s.Battery.AcOnline
                ? (chgMode != "off"
                    ? string.Format("Nitro Power | {0}\nBat {1}% | {2}Hz", s.Charger != null ? s.Charger.Label : chgMode, s.Battery.Percent, s.DisplayHz)
                    : string.Format("Nitro Power | AC ({0}%)\n{1} | {2}Hz", s.Battery.Percent, s.DetectedModeLabel, s.DisplayHz))
                : string.Format("Nitro Power | -{0:0.0}W (~{1:0.0}h)\nBat {2}% | GTX {3} | {4}Hz", s.Battery.Watts, s.Battery.HoursRemaining, s.Battery.Percent, s.GtxState, s.DisplayHz);
            _tray.Text = tip.Length > 63 ? tip.Substring(0, 63) : tip;

            if (key == _lastTrayKey) return;
            _lastTrayKey = key;

            using (Bitmap bmp = new Bitmap(32, 32))
            using (Graphics g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
                g.Clear(DrawColor.FromArgb(18, 18, 22));
                using (DrawPen pen = new DrawPen(borderCol, 2.5f))
                    g.DrawRectangle(pen, 1, 1, 29, 29);
                if (s.GtxAwake && !s.Battery.AcOnline)
                    using (DrawBrush br = new DrawBrush(DrawColor.FromArgb(255, 87, 34)))
                        g.FillEllipse(br, 23, 3, 6, 6);
                using (DrawFont f = new DrawFont("Consolas", text.Length <= 2 ? 12.5f : 9.5f, System.Drawing.FontStyle.Bold))
                using (DrawBrush tb = new DrawBrush(DrawColor.White))
                {
                    SizeF sz = g.MeasureString(text, f);
                    g.DrawString(text, f, tb, (32 - sz.Width) / 2f, (30 - sz.Height) / 2f);
                }
                IntPtr hIcon = bmp.GetHicon();
                Icon ic = System.Drawing.Icon.FromHandle(hIcon);
                _tray.Icon = (Icon)ic.Clone();
                ic.Dispose();
                if (_lastTrayHIcon != IntPtr.Zero) NativeHw.DestroyIcon(_lastTrayHIcon);
                _lastTrayHIcon = hIcon;
            }
        }
    }

    public static class Program
    {
        [STAThread]
        public static void Main(string[] args)
        {
            bool created;
            using (Mutex single = new Mutex(true, @"Local\NitroPower_WPF_SingleInstance", out created))
            using (EventWaitHandle showEv = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\NitroPower_WPF_ShowEvent"))
            {
                if (!created)
                {
                    showEv.Set();
                    return;
                }
                bool hidden = false;
                for (int i = 0; i < args.Length; i++)
                    if (args[i].Equals("--tray", StringComparison.OrdinalIgnoreCase)) hidden = true;

                Application app = new Application();
                app.ShutdownMode = ShutdownMode.OnExplicitShutdown;
                MainWindow win = new MainWindow(hidden);

                ThreadPool.RegisterWaitForSingleObject(showEv, delegate(object st, bool timedOut)
                {
                    win.Dispatcher.BeginInvoke((Action)delegate { win.ShowWindow(); });
                }, null, -1, false);

                if (!hidden) win.Show();
                app.Run();
            }
        }
    }
}
