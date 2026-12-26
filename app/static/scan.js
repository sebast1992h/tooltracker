"use strict";
// Etiketten nacheinander scannen und gemeinsam bearbeiten.
(() => {
  const root = document.querySelector("[data-scanner]");
  const $ = (selector) => root.querySelector(selector);
  const video = $("[data-video]"), view = $("[data-view]"), status = $("[data-status]");
  const form = $("[data-collected]"), list = $("[data-list]"), target = document.getElementById("target");
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", { willReadFrequently: true });
  const native = "BarcodeDetector" in window ? new BarcodeDetector({ formats: ["qr_code"] }) : null;
  let stream = null, last = "", lastAt = 0, busy = false;

  const say = (text, bad) => { status.textContent = text; status.classList.toggle("alert", !!bad); status.classList.toggle("hint", !bad); };
  const flash = (text) => {
    const box = $("[data-flash]");
    box.textContent = text; box.classList.remove("on"); void box.offsetWidth; box.classList.add("on");
    navigator.vibrate?.(60);
  };

  // Liste
  const rows = () => [...list.children];
  const refresh = () => {
    const count = rows().filter((r) => r.dataset.id).length;
    form.hidden = !rows().length && !target.value;
    $("[data-scan-count]").textContent = count + (count === 1 ? " Werkzeug" : " Werkzeuge");
    for (const button of form.querySelectorAll("[data-need]")) button.hidden = !rows().some((r) => r.dataset.state === button.dataset.need);
    try { sessionStorage.setItem("scan", JSON.stringify(rows().filter((r) => r.dataset.id).map((r) => r.dataset.id))); } catch {}
  };
  const addRow = ({ id, name, text, state, url }) => {
    if (id && list.querySelector(`[data-id="${id}"]`)) return false;
    const row = document.createElement("li");
    const label = document.createElement("span"), small = document.createElement("span");
    label.className = "grow"; small.className = state === "defect" ? "status status-overdue" : "muted";
    if (url) { const a = document.createElement("a"); a.href = url; a.textContent = name; label.append(a); } else label.append(name);
    small.textContent = text; label.append(document.createElement("br"), small); row.append(label);
    if (id) {
      row.dataset.id = id; row.dataset.state = state;
      const input = document.createElement("input");
      input.type = "hidden"; input.name = "ids"; input.value = id; row.append(input);
    }
    const remove = document.createElement("button");
    remove.type = "button"; remove.className = "icon-btn"; remove.textContent = "×";
    remove.setAttribute("aria-label", name + " aus der Liste nehmen");
    remove.addEventListener("click", () => { row.remove(); refresh(); });
    row.append(remove); list.prepend(row);
    return true;
  };

  const lookUp = async (kind, id) => {
    const response = await fetch(`/scan/item?kind=${kind}&id=${id}`);
    const data = await response.json();
    if (!response.ok) { say(data.message || "Dieses Etikett kenne ich nicht.", true); return; }
    if (data.kind === "o") {
      target.value = data.path; flash(data.path);
      say(`Ziel zum Umräumen: ${data.path}`);
    } else if (data.kind === "v") {
      if (!list.querySelector(`a[href="${data.url}"]`)) addRow({ name: data.name, text: data.text, url: data.url });
      flash(data.name); say(`${data.name}: ${data.text}. Tippe darauf, um die Menge zu ändern.`);
    } else {
      const fresh = data.tools.filter((t) => addRow({ ...t, state: t.away ? "away" : t.defect ? "defect" : "free" }));
      const name = data.name || data.tools[0]?.name || "Leeres Set";
      flash(name); say(fresh.length ? `${name} erfasst.` : `${name} steht schon in der Liste.`);
    }
    refresh();
  };

  const read = async (text) => {
    const now = Date.now();
    if (busy || (text === last && now - lastAt < 2500)) return;
    last = text; lastAt = now;
    // Nur der Pfad zählt, damit alte Etiketten auch nach einem Umzug funktionieren.
    const match = /^https?:\/\/[^/]+\/([tosv])\/(\d{1,9})\/?$/i.exec(text.trim());
    if (!match) { say("Das ist kein Etikett von ToolTracker.", true); return; }
    busy = true;
    try { await lookUp(match[1].toLowerCase(), match[2]); }
    catch { say("Keine Verbindung zum Server.", true); last = ""; }
    finally { busy = false; }
  };

  const decode = async (source, width, height) => {
    if (native) {
      try { const found = await native.detect(source); return found[0]?.rawValue || ""; } catch {}
    }
    const scale = Math.min(1, 900 / Math.max(width, height));
    canvas.width = Math.round(width * scale); canvas.height = Math.round(height * scale);
    context.drawImage(source, 0, 0, canvas.width, canvas.height);
    const image = context.getImageData(0, 0, canvas.width, canvas.height);
    return jsQR(image.data, image.width, image.height, { inversionAttempts: "dontInvert" })?.data || "";
  };

  const loop = async () => {
    if (!stream) return;
    if (video.readyState >= 2 && !busy) {
      const text = await decode(video, video.videoWidth, video.videoHeight);
      if (text) await read(text);
    }
    setTimeout(loop, 120);
  };

  const stop = () => {
    stream?.getTracks().forEach((t) => t.stop());
    stream = null; view.hidden = true; $("[data-start]").textContent = "Kamera starten";
  };
  $("[data-start]").addEventListener("click", async () => {
    if (stream) { stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia) {
      say("Die Live-Kamera geht nur über eine HTTPS-Adresse. Nimm solange „Foto auswerten“.", true); return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1280 } }, audio: false });
      video.srcObject = stream; view.hidden = false; await video.play();
      $("[data-start]").textContent = "Kamera beenden";
      say("Halte die Kamera auf ein Etikett.");
      loop();
    } catch (error) {
      stop();
      say(error.name === "NotAllowedError" ? "Der Zugriff auf die Kamera ist gesperrt. Erlaube ihn in den Einstellungen des Browsers."
        : "Es ließ sich keine Kamera starten. Nimm solange „Foto auswerten“.", true);
    }
  });
  addEventListener("pagehide", stop);

  $("[data-photo-scan]").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    say("Foto wird ausgewertet …");
    try {
      const image = await createImageBitmap(file);
      const text = await decode(image, image.width, image.height);
      last = "";
      if (text) await read(text); else say("Auf dem Foto ist kein Code zu erkennen. Geh näher heran.", true);
    } catch { say("Dieses Foto lässt sich nicht lesen.", true); }
  });

  // „Verleihen“ nimmt nur, was da ist, „Zurücknehmen“ nur, was weg ist
  for (const button of form.querySelectorAll("[data-need]")) button.addEventListener("click", () => {
    for (const row of rows()) { const input = row.querySelector("input"); if (input) input.disabled = row.dataset.state !== button.dataset.need; }
    setTimeout(() => form.querySelectorAll("input[name=ids]").forEach((i) => { i.disabled = false; }), 500);
  });

  $("[data-clear]").addEventListener("click", () => { list.replaceChildren(); target.value = ""; last = ""; refresh(); });
  target.addEventListener("input", refresh);

  // Nach „Zurück“ im Browser oder dem Umräumen die Liste mit frischem Stand wieder aufbauen
  (async () => {
    let ids = [];
    try { ids = JSON.parse(sessionStorage.getItem("scan") || "[]"); } catch {}
    for (const id of ids.reverse()) {
      try {
        const response = await fetch(`/scan/item?kind=t&id=${encodeURIComponent(id)}`);
        if (response.ok) for (const t of (await response.json()).tools) addRow({ ...t, state: t.away ? "away" : t.defect ? "defect" : "free" });
      } catch {}
    }
    refresh();
  })();
})();
