#Requires -RunAsAdministrator
param(
    [switch]$AutoClose
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$tempSetupDir = Join-Path $env:TEMP "ZhanulMicro_setup"
New-Item -ItemType Directory -Path $tempSetupDir -Force | Out-Null
$logPath = Join-Path $tempSetupDir "setup_zhanulmicro.log"
Start-Transcript -Path $logPath -Force | Out-Null

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "   Автонастройка виртуального микрофона ZhanulMicro" -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan

$csharpCode = @"
using System;
using System.Runtime.InteropServices;

public static class KokoroAudioSetup
{
    private const uint STGM_READ = 0;
    private const uint STGM_READWRITE = 2;
    private const uint DEVICE_STATE_ACTIVE = 1;

    [StructLayout(LayoutKind.Sequential)]
    public struct PROPERTYKEY
    {
        public Guid fmtid;
        public uint pid;
    }

    [StructLayout(LayoutKind.Explicit)]
    public struct PROPVARIANT
    {
        [FieldOffset(0)] public ushort vt;
        [FieldOffset(8)] public IntPtr pwszVal;
        [FieldOffset(16)] public ulong pad;
    }

    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    private class MMDeviceEnumeratorCom {}

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDeviceEnumerator
    {
        int EnumAudioEndpoints(int dataFlow, uint dwStateMask, out IMMDeviceCollection ppDevices);
        int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
    }

    [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDeviceCollection
    {
        int GetCount(out uint pcDevices);
        int Item(uint nDevice, out IMMDevice ppDevice);
    }

    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IMMDevice
    {
        int Activate(ref Guid iid, uint dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
        int OpenPropertyStore(uint stgmAccess, out IPropertyStore ppProperties);
        int GetId([MarshalAs(UnmanagedType.LPWStr)] out string ppstrId);
        int GetState(out uint pdwState);
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IPropertyStore
    {
        int GetCount(out uint cProps);
        int GetAt(uint iProp, out PROPERTYKEY pkey);
        int GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
        int SetValue(ref PROPERTYKEY key, ref PROPVARIANT propvar);
        int Commit();
    }

    [ComImport, Guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")]
    private class PolicyConfigClientCom {}

    [ComImport, Guid("f8679f50-850a-41cf-9c72-430f290290c8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IPolicyConfig
    {
        int GetMixFormat([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, IntPtr ppFormat);
        int GetDeviceFormat([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, int bDefault, IntPtr ppFormat);
        int ResetDeviceFormat([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName);
        int SetDeviceFormat([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, IntPtr pEndpointFormat, IntPtr MixFormat);
        int GetProcessingPeriod([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, int bDefault, IntPtr pmftDefaultPeriod, IntPtr pmftMinimumPeriod);
        int SetProcessingPeriod([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, IntPtr pmftPeriod);
        int GetShareMode([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, IntPtr pMode);
        int SetShareMode([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, IntPtr mode);
        int GetPropertyValue([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, ref PROPERTYKEY key, out PROPVARIANT pv);
        int SetPropertyValue([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, ref PROPERTYKEY key, ref PROPVARIANT pv);
        int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, int role);
        int SetEndpointVisibility([MarshalAs(UnmanagedType.LPWStr)] string pszDeviceName, int bVisible);
    }

    [DllImport("ole32.dll")]
    private static extern int PropVariantClear(ref PROPVARIANT pvar);

    private static PROPERTYKEY PKEY_Device_DeviceDesc = new PROPERTYKEY {
        fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 2
    };
    private static PROPERTYKEY PKEY_Device_FriendlyName = new PROPERTYKEY {
        fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14
    };

    private static string GetStrProp(IPropertyStore store, PROPERTYKEY key)
    {
        PROPVARIANT pv;
        if (store.GetValue(ref key, out pv) == 0 && pv.vt == 31 && pv.pwszVal != IntPtr.Zero)
        {
            string val = Marshal.PtrToStringUni(pv.pwszVal);
            PropVariantClear(ref pv);
            return val ?? "";
        }
        PropVariantClear(ref pv);
        return "";
    }

    private static bool SetStrProp(IPropertyStore store, PROPERTYKEY key, string newValue)
    {
        PROPVARIANT pv = new PROPVARIANT();
        pv.vt = 31; // VT_LPWSTR
        pv.pwszVal = Marshal.StringToCoTaskMemUni(newValue);
        try
        {
            int hr = store.SetValue(ref key, ref pv);
            if (hr != 0) return false;
            hr = store.Commit();
            return hr == 0;
        }
        finally
        {
            Marshal.FreeCoTaskMem(pv.pwszVal);
        }
    }

    public static string GetDefaultRenderId()
    {
        try
        {
            var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumeratorCom());
            IMMDevice dev;
            if (enumerator.GetDefaultAudioEndpoint(0, 0, out dev) == 0 && dev != null)
            {
                string id;
                if (dev.GetId(out id) == 0) return id ?? "";
            }
        }
        catch {}
        return "";
    }

    public static void SetDefaultRenderId(string deviceId)
    {
        if (string.IsNullOrEmpty(deviceId)) return;
        try
        {
            var policy = (IPolicyConfig)(new PolicyConfigClientCom());
            policy.SetDefaultEndpoint(deviceId, 0); // eConsole
            policy.SetDefaultEndpoint(deviceId, 1); // eMultimedia
            policy.SetDefaultEndpoint(deviceId, 2); // eCommunications
        }
        catch (Exception ex)
        {
            Console.WriteLine("  [Warn] Could not restore default render device: " + ex.Message);
        }
    }

    public static int RenameVBCable()
    {
        int renamed = 0;
        var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumeratorCom());

        // flow: 0 = Render (Playback), 1 = Capture (Recording / Microphone)
        for (int flow = 0; flow <= 1; flow++)
        {
            int renderRenamed = 0;
            IMMDeviceCollection col;
            if (enumerator.EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE, out col) != 0) continue;
            uint count;
            col.GetCount(out count);
            for (uint i = 0; i < count; i++)
            {
                IMMDevice dev;
                col.Item(i, out dev);
                IPropertyStore roStore;
                if (dev.OpenPropertyStore(STGM_READ, out roStore) != 0) continue;
                string friendly = GetStrProp(roStore, PKEY_Device_FriendlyName);
                string desc = GetStrProp(roStore, PKEY_Device_DeviceDesc);

                bool isVBCable = friendly.IndexOf("VB-Audio Virtual Cable", StringComparison.OrdinalIgnoreCase) >= 0
                              || desc.IndexOf("CABLE Output", StringComparison.OrdinalIgnoreCase) >= 0
                              || desc.IndexOf("CABLE Input", StringComparison.OrdinalIgnoreCase) >= 0
                              || desc.IndexOf("KokoroMicro", StringComparison.OrdinalIgnoreCase) >= 0
                              || desc.IndexOf("ZhanulMicro", StringComparison.OrdinalIgnoreCase) >= 0;
                if (!isVBCable) continue;

                string targetName;
                if (flow == 1)
                {
                    targetName = "ZhanulMicro";
                }
                else
                {
                    targetName = (renderRenamed == 0) ? "ZhanulMicro Input" : "ZhanulMicro Input (Aux)";
                    renderRenamed++;
                }
                IPropertyStore rwStore;
                if (dev.OpenPropertyStore(STGM_READWRITE, out rwStore) == 0)
                {
                    if (SetStrProp(rwStore, PKEY_Device_DeviceDesc, targetName))
                    {
                        Console.WriteLine("  [OK] " + friendly + " -> " + targetName);
                        renamed++;
                    }
                }
            }
        }
        return renamed;
    }
}
"@

Add-Type -TypeDefinition $csharpCode -Language CSharp -ErrorAction Stop

$origRenderId = [KokoroAudioSetup]::GetDefaultRenderId()
Write-Host "Сохранено текущее устройство воспроизведения: $origRenderId" -ForegroundColor DarkGray

function Test-VBCableInstalled {
    $devs = Get-PnpDevice -Class AudioEndpoint -Status OK -ErrorAction SilentlyContinue
    foreach ($d in $devs) {
        if ($d.FriendlyName -match "VB-Audio Virtual Cable|CABLE Output|KokoroMicro|ZhanulMicro") {
            return $true
        }
    }
    return $false
}

if (-not (Test-VBCableInstalled)) {
    $localSetup = Join-Path $scriptDir "vbcable\extracted\VBCABLE_Setup_x64.exe"
    if (-not (Test-Path $localSetup)) {
        Write-Host "[1/3] Скачивание драйвера VB-Audio Virtual Cable..." -ForegroundColor Yellow
        $workDir = Join-Path $tempSetupDir "vbcable"
        New-Item -ItemType Directory -Path $workDir -Force | Out-Null
        $zipPath = Join-Path $workDir "VBCABLE_Driver_Pack46.zip"
        Invoke-WebRequest -Uri "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip" -OutFile $zipPath -UseBasicParsing -TimeoutSec 60
        Expand-Archive -Path $zipPath -DestinationPath (Join-Path $workDir "extracted") -Force
        $localSetup = Join-Path $workDir "extracted\VBCABLE_Setup_x64.exe"
    } else {
        Write-Host "[1/3] Используется локальный пакет VB-Cable: $localSetup" -ForegroundColor Green
    }

    Write-Host "[2/3] Тихая установка драйвера VB-Audio Virtual Cable..." -ForegroundColor Yellow
    $proc = Start-Process -FilePath $localSetup -ArgumentList "-i -h" -WorkingDirectory (Split-Path -Parent $localSetup) -Wait -PassThru
    Write-Host "  Установщик завершился с кодом: $($proc.ExitCode)" -ForegroundColor Cyan

    # Wait for Windows PnP to register the new audio endpoints
    for ($attempt = 0; $attempt -lt 15; $attempt++) {
        if (Test-VBCableInstalled) { break }
        Start-Sleep -Seconds 1
    }
} else {
    Write-Host "[1/3] Драйвер VB-Audio Virtual Cable уже установлен." -ForegroundColor Green
}

Write-Host "[3/3] Переименование виртуального микрофона в 'ZhanulMicro'..." -ForegroundColor Yellow
$renamedCount = 0
for ($try = 0; $try -lt 5; $try++) {
    $renamedCount = [KokoroAudioSetup]::RenameVBCable()
    if ($renamedCount -ge 2) { break }
    Start-Sleep -Seconds 1
}

if ($origRenderId) {
    Write-Host "Восстановление ваших наушников/динамиков как устройства вывода по умолчанию..." -ForegroundColor Yellow
    [KokoroAudioSetup]::SetDefaultRenderId($origRenderId)
}

Write-Host ""
Write-Host "Активные аудиоустройства:" -ForegroundColor Cyan
Get-PnpDevice -Class AudioEndpoint -Status OK | Select-Object -ExpandProperty FriendlyName | ForEach-Object { Write-Host "  - $_" }

if ($renamedCount -gt 0) {
    Write-Host ""
    Write-Host "ГОТОВО! Устройство ZhanulMicro настроено ($renamedCount endpoints)." -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "Внимание: устройства VB-Cable ещё не видны (возможно, Windows требует перезагрузку или подтверждение драйвера)." -ForegroundColor Yellow
}

Stop-Transcript | Out-Null
if (-not $AutoClose) {
    Read-Host "Нажмите Enter чтобы закрыть окно"
}
