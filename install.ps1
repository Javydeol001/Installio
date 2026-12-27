# Puts Installio on the desktop and in the Start menu. Run it again if you move this folder.
$ErrorActionPreference = 'Stop'
$python = Join-Path $HOME '.multi-downloader\venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw "The Python environment is missing: $python" }

# The shortcuts carry the same Windows ID as the running app, so pinning it to the taskbar works properly
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes;
public static class InstallioShortcut {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface ILink {
    void GetPath(IntPtr f, int n, IntPtr d, uint g); void GetIDList(out IntPtr p); void SetIDList(IntPtr p);
    void GetDescription(IntPtr s, int n); void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetWorkingDirectory(IntPtr s, int n); void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetArguments(IntPtr s, int n); void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetHotkey(out short k); void SetHotkey(short k); void GetShowCmd(out int c); void SetShowCmd(int c);
    void GetIconLocation(IntPtr s, int n, out int i); void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r); void Resolve(IntPtr h, uint f);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
  }
  [StructLayout(LayoutKind.Sequential, Pack = 4)] struct Key { public Guid id; public uint pid; }
  [StructLayout(LayoutKind.Sequential)] struct Value { public ushort vt, a, b, c; public IntPtr p; public IntPtr q; }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IStore { void GetCount(out uint c); void GetAt(uint i, out Key k); void GetValue(ref Key k, out Value v); void SetValue(ref Key k, ref Value v); void Commit(); }
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class Link { }
  public static void Make(string file, string target, string args, string folder, string icon, string id) {
    var link = (ILink)new Link();
    link.SetPath(target); link.SetArguments(args); link.SetWorkingDirectory(folder); link.SetIconLocation(icon, 0);
    link.SetDescription("Download, split and edit clips and sound");
    var key = new Key { id = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
    var value = new Value { vt = 31, p = Marshal.StringToCoTaskMemUni(id) };
    var store = (IStore)link; store.SetValue(ref key, ref value); store.Commit();
    Marshal.FreeCoTaskMem(value.p);
    ((IPersistFile)link).Save(file, true);
  }
}
'@
foreach ($place in 'Desktop', 'Programs') {
    $file = Join-Path ([Environment]::GetFolderPath($place)) 'Installio.lnk'
    [InstallioShortcut]::Make($file, $python, "`"$PSScriptRoot\app.py`"", $PSScriptRoot, "$PSScriptRoot\installio.ico", 'Installio.App')
    if (Test-Path $file) { "Made: $file" }
}
