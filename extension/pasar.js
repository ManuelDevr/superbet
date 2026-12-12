// Pasa las lecturas a la PC. llave.js lo crea `python servidor/llave.py` y no va a git.
importScripts("llave.js");
chrome.runtime.onMessage.addListener((m, quien, responder) => {
  if (quien.id !== chrome.runtime.id || !Array.isArray(m?.lecturas)) return;
  fetch("http://127.0.0.1:8790/api/lecturas", {method: "POST",
    headers: {"Content-Type": "application/json", "X-Llave": LLAVE},
    body: JSON.stringify(m)}).then(r => r.json()).then(responder).catch(() => responder(null));
  return true;
});
