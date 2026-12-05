$procs = Get-CimInstance Win32_Process -Filter "name='python.exe' or name='py.exe'" |
         Where-Object { $_.CommandLine -like '*dash_server*' }
foreach ($p in $procs) { try { Stop-Process -Id $p.ProcessId -Force } catch {} }
