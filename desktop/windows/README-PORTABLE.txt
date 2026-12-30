ElephantTavern portable

If you can, prefer ElephantTavern-Setup-x64.exe. The installer adds Start Menu
shortcuts and the phone firewall rule. This zip does not.

Run ElephantTavern.exe. Your browser should open to http://127.0.0.1:8000.
Saves, keys, and worlds live in %APPDATA%\ElephantTavern, not next to this exe.

Closing the last browser page quits the engine after a few seconds. A refresh,
another tab, or a phone that still has the page open keeps it running. If you
started it and no page ever opened, end ElephantTavern.exe in Task Manager.

Phone on the same Wi-Fi: open Settings → Phone and pair over HTTPS. First allow the exe on
Private networks by running add-firewall-rule.bat (it asks once), or allow
ElephantTavern.exe yourself in Windows Security for TCP 8443 on
Private only. Leave the firewall on.

Before you chat, the Setup sheet connects OpenRouter, takes a key, or downloads a model. Skip is allowed; Talk waits until a model is ready.
