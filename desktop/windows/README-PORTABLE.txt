ElephantTavern portable

If you can, prefer ElephantTavern-Setup-x64.exe. The installer adds Start Menu
shortcuts and the phone firewall rule. This zip does not.

Run ElephantTavern.exe. Your browser should open to http://127.0.0.1:8000.
Saves, keys, and worlds live in %APPDATA%\ElephantTavern, not next to this exe.

Closing the browser tab does not stop the engine. End ElephantTavern.exe in Task
Manager when you are finished.

Phone on the same Wi-Fi: open Settings → Phone and pair over HTTPS. First allow the exe on
Private networks by running add-firewall-rule.bat (it asks once), or allow
ElephantTavern.exe yourself in Windows Security for TCP 8000 and 8443 on
Private only. Leave the firewall on.

Before you chat, the Setup sheet asks for a key or Ollama. Skip is allowed; Talk waits until a backend is ready.
