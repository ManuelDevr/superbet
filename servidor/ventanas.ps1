# Brave aparte (perfil propio, sin cuentas) que lee las casas fuera de la pantalla.
#   ventanas.ps1 abrir | mostrar | esconder | cerrar
# No finge ser otra cosa: es un Brave normal. Si una casa pide verificar que eres humano, usa "mostrar".
param([ValidateSet('abrir','mostrar','esconder','cerrar')][string]$Orden = 'abrir', [ValidateSet(1,2)][int]$Filas = 1)
Add-Type @'
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class SB { public delegate bool P(IntPtr h, IntPtr l);
[DllImport("user32.dll")] static extern bool EnumWindows(P p, IntPtr l);
[DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
[DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
[DllImport("user32.dll")] static extern int GetWindowTextLength(IntPtr h);
[DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h,int i);
[DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h,int i,int v);
[DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int c);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
[DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h,IntPtr z,int x,int y,int w,int t,uint f);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool c);
[DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
public static bool EsDe(IntPtr h, uint id){ uint p; GetWindowThreadProcessId(h, out p); return p==id; }
public static void AlFrente(IntPtr h){ if(h==IntPtr.Zero||GetForegroundWindow()==h)return; uint x, m=GetCurrentThreadId(), f=GetWindowThreadProcessId(GetForegroundWindow(), out x); AttachThreadInput(m,f,true); SetForegroundWindow(h); AttachThreadInput(m,f,false); }
public static List<IntPtr> De(uint id){ var o=new List<IntPtr>(); EnumWindows((h,l)=>{uint p;GetWindowThreadProcessId(h,out p);var c=new StringBuilder(99);GetClassName(h,c,99);if(p==id&&IsWindowVisible(h)&&c.ToString()=="Chrome_WidgetWin_1"&&GetWindowTextLength(h)>0)o.Add(h);return true;},IntPtr.Zero); return o; }
// 0x80 = no sale en la barra de tareas; 0x10 = no roba el foco
public static void Esconder(IntPtr h,int n){ ShowWindow(h,4); int e=GetWindowLong(h,-20); if((e&0x80)==0){ShowWindow(h,0);SetWindowLong(h,-20,(e|0x80)&~0x40000);} SetWindowPos(h,IntPtr.Zero,-6000-n*1300,0,1200,1000,0x14); ShowWindow(h,4); }
public static void Mostrar(IntPtr h,int n){ ShowWindow(h,0); SetWindowLong(h,-20,GetWindowLong(h,-20)&~0x80); SetWindowPos(h,IntPtr.Zero,n*640,0,640,1040,0x14); ShowWindow(h,4); } }
'@
$perfil = Join-Path $env:LOCALAPPDATA 'SurebetsBrave'
$brave = 'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe'
$ext = Join-Path (Split-Path $PSScriptRoot) 'extension'
function Get-Madre { Get-CimInstance Win32_Process -Filter "Name='brave.exe'" | Where-Object { $_.CommandLine -like "*SurebetsBrave*" -and $_.CommandLine -notlike '*--type=*' } | Select-Object -First 1 }
function Set-Todas([string]$modo) { $m = Get-Madre; if (-not $m) { return 0 }; $n = 0; foreach ($h in [SB]::De($m.ProcessId)) { [SB]::$modo($h, $n); $n++ }; $n }
switch ($Orden) {
  'mostrar'  { "ventanas: $(Set-Todas 'Mostrar')" }
  'esconder' { "ventanas: $(Set-Todas 'Esconder')" }
  'cerrar'   { $m = Get-Madre; if ($m) { foreach ($h in [SB]::De($m.ProcessId)) { [void][SB]::PostMessage($h, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }; foreach ($i in 1..16) { Start-Sleep -Milliseconds 500; if (-not (Get-Madre)) { break } }; if (Get-Madre) { Stop-Process -Id $m.ProcessId -Confirm:$false }; 'cerrado' } else { 'no estaba abierto' } }
  'abrir' {
    if (Get-Madre) { 'ya estaba abierto'; break }
    $comun = @("--user-data-dir=`"$perfil`"", '--no-first-run', '--no-default-browser-check', '--mute-audio', '--blink-settings=imagesEnabled=false', "--load-extension=`"$ext`"",
      '--disable-features=CalculateNativeWinOcclusion,DisableLoadExtensionCommandLineSwitch', '--disable-backgrounding-occluded-windows',
      '--disable-renderer-backgrounding', '--disable-background-timer-throttling', '--window-position=-6000,0', '--window-size=1200,1000', '--new-window')
    # con -Filas 2 (mas rapido, pero unos 1.2 GB mas de memoria) hay dos por casa: la fila 1 pasa por las ligas y la 2 por los partidos. Al abrir, el frente vuelve a quien lo tenía (la película)
    $antes = [SB]::GetForegroundWindow()
    foreach ($fila in $(if ($Filas -eq 2) { 1, 2 } else { '' })) { foreach ($u in 'https://www.betano.pe/sport/futbol/', 'https://www.betsson.pe/es/apuestas-deportivas/futbol/champions-league/uefa-champions-league', 'https://stake.pe/sports/soccer') {
      Start-Process $brave -ArgumentList ($comun + "$u#surebets-auto$fila")
      foreach ($i in 1..12) { Start-Sleep -Milliseconds 250; [void](Set-Todas 'Esconder'); if ([SB]::EsDe([SB]::GetForegroundWindow(), (Get-Madre).ProcessId)) { [SB]::AlFrente($antes) } }
    } }
    # prioridad baja: que no trabe las pelis
    $m = Get-Madre; if ($m) { Get-CimInstance Win32_Process -Filter "Name='brave.exe'" | Where-Object { $_.ProcessId -eq $m.ProcessId -or $_.ParentProcessId -eq $m.ProcessId } | ForEach-Object { try { (Get-Process -Id $_.ProcessId -ErrorAction Stop).PriorityClass = 'Idle' } catch {} } }
    $n = Set-Todas 'Esconder'; [SB]::AlFrente($antes); "ventanas escondidas: $n"
  }
}
