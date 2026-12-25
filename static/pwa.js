/* Progressive enhancement only: unsupported browsers keep the normal website. */
(() => {
  "use strict";
  const w = window;
  const d = document;
  const n = navigator;
  let deferredPrompt = null;
  let installing = false;
  let installed = false;
  let reconnectTimer = null;
  const displayMode = w.matchMedia ? w.matchMedia("(display-mode: standalone)") : null;
  const dialog = d.querySelector("#pwa-install-dialog");

  function standalone() {
    return installed || Boolean(displayMode?.matches || n.standalone === true);
  }
  function updateInstalledState() {
    d.documentElement.classList.toggle("pwa-installed", standalone());
    if (standalone() && dialog?.open) closeDialog();
  }
  function closeDialog() {
    if (!dialog) return;
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
  }
  function instructionPlatform() {
    // iPad may identify itself as a Mac when requesting a desktop website.
    const platform = n.platform || "";
    const ua = n.userAgent || "";
    if (/iPad|iPhone|iPod/i.test(ua) || (/Mac/i.test(platform) && n.maxTouchPoints > 1)) return "ios";
    if (/Android/i.test(ua)) return "android";
    return "desktop";
  }
  function showInstructions() {
    if (!dialog || standalone()) return;
    const target = instructionPlatform();
    for (const section of dialog.querySelectorAll("[data-pwa-platform]")) {
      section.hidden = section.dataset.pwaPlatform !== target;
    }
    if (!dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    }
  }
  async function requestInstall() {
    if (standalone() || installing) return;
    if (!deferredPrompt) { showInstructions(); return; }
    const prompt = deferredPrompt;
    deferredPrompt = null; // The browser prompt is single-use.
    installing = true;
    try {
      // Called directly from a trusted user click.
      await prompt.prompt();
      await prompt.userChoice;
    } catch (_) {
      showInstructions();
    } finally {
      installing = false;
    }
  }

  w.addEventListener("beforeinstallprompt", event => {
    if (standalone()) return;
    event.preventDefault();
    deferredPrompt = event;
  });
  w.addEventListener("appinstalled", () => {
    installed = true;
    deferredPrompt = null;
    updateInstalledState();
  });
  if (displayMode?.addEventListener) displayMode.addEventListener("change", updateInstalledState);
  else if (displayMode?.addListener) displayMode.addListener(updateInstalledState);
  updateInstalledState();

  // Delegation survives existing app.js page re-renders without modifying its routing.
  d.addEventListener("click", event => {
    const target = event.target?.closest?.("[data-pwa-install], [data-pwa-close], [data-pwa-retry]");
    if (!target) return;
    if (target.hasAttribute("data-pwa-install")) {
      event.preventDefault();
      void requestInstall();
    } else if (target.hasAttribute("data-pwa-close")) {
      event.preventDefault();
      closeDialog();
    } else if (target.hasAttribute("data-pwa-retry")) {
      event.preventDefault();
      if (w.location.pathname === "/pwa-offline") w.location.assign("/");
      else w.location.reload();
    }
  });

  const connection = d.querySelector("#pwa-connection-status");
  function offlineNotice() {
    if (!connection) return;
    if (reconnectTimer !== null) w.clearTimeout(reconnectTimer);
    reconnectTimer = null;
    connection.hidden = false;
    connection.classList.remove("pwa-online");
    connection.textContent = "Sem conexão. Dados exibidos podem estar desatualizados; palpites, saldo e demais ações precisam de confirmação online.";
  }
  function onlineNotice() {
    if (!connection) return;
    connection.hidden = false;
    connection.classList.add("pwa-online");
    connection.textContent = "Conexão restabelecida. Aguarde a atualização dos dados antes de confirmar novas ações.";
    if (reconnectTimer !== null) w.clearTimeout(reconnectTimer);
    reconnectTimer = w.setTimeout(() => { connection.hidden = true; }, 6500);
  }
  w.addEventListener("offline", offlineNotice);
  w.addEventListener("online", onlineNotice);
  if (n.onLine === false) offlineNotice();

  // No registration or update is allowed to force a reload or modify login state.
  if (w.isSecureContext && "serviceWorker" in n && !d.body.classList.contains("pwa-offline-page")) {
    const register = () => n.serviceWorker.register("/sw.js", {scope: "/", updateViaCache: "none"}).catch(() => {
      // A browser policy, security setting or unavailable worker must not break the site.
    });
    if (d.readyState === "complete") void register();
    else w.addEventListener("load", () => void register(), {once: true});
  }
})();
