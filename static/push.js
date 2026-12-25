/* Optional per-device push settings. No polling or permission prompt on page load. */
(() => {
  "use strict";
  const dialog = document.querySelector("#push-settings-dialog");
  if (!dialog) return;
  const status = dialog.querySelector("[data-push-status]");
  const enable = dialog.querySelector("[data-push-enable]");
  const disable = dialog.querySelector("[data-push-disable]");
  const test = dialog.querySelector("[data-push-test]");
  let registration = null, config = null, subscription = null, busy = false, generation = 0;
  const supported = () => window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const ios = () => /iPad|iPhone|iPod/i.test(navigator.userAgent || "") ||
    (/Mac/i.test(navigator.platform || "") && navigator.maxTouchPoints > 1);
  const installed = () => navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  async function request(action, payload = {}) {
    const response = await fetch("/api/push/" + action, {
      method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "Não foi possível concluir a solicitação.");
    return data;
  }
  function show(message, kind = "") {
    status.textContent = message;
    status.dataset.kind = kind;
  }
  function controls() {
    const granted = supported() && Notification.permission === "granted";
    enable.hidden = Boolean(config?.enabled) || !config?.configured || !registration || (supported() && Notification.permission === "denied");
    disable.hidden = !subscription && !config?.enabled;
    test.hidden = !config?.enabled || !granted;
    enable.disabled = disable.disabled = test.disabled = busy;
  }
  function keyBytes(key) {
    const value = atob(key.replace(/-/g,"+").replace(/_/g,"/") + "=".repeat((4-key.length%4)%4));
    return Uint8Array.from(value, char => char.charCodeAt(0));
  }
  function workerSupportsPush(worker) {
    if (!worker || typeof MessageChannel !== "function") return Promise.resolve(false);
    return new Promise(resolve => {
      const channel = new MessageChannel();
      const finish = value => { clearTimeout(timer); channel.port1.close(); resolve(value); };
      const timer = setTimeout(() => finish(false), 650);
      channel.port1.onmessage = event => finish(event.data?.type === "FUTSCORES_PUSH_READY" && event.data?.version === 2);
      try { worker.postMessage({type:"FUTSCORES_PUSH_CHECK"},[channel.port2]); }
      catch (_) { finish(false); }
    });
  }
  async function findRegistration() {
    const reg = await navigator.serviceWorker.getRegistration("/");
    if (!reg) throw new Error("Abra novamente o FUTSCORES para preparar o aplicativo.");
    if (await workerSupportsPush(reg.active)) return reg;
    // Activate only on explicit entry into settings. No forced refresh of app or drafts.
    await Promise.race([reg.update().catch(() => {}), sleep(3500)]);
    for (let i=0;i<7;i++) {
      if (reg.waiting) reg.waiting.postMessage({type:"FUTSCORES_PUSH_ACTIVATE"});
      if (await workerSupportsPush(reg.active)) return reg;
      await sleep(300);
    }
    throw new Error("O aplicativo está atualizando. Feche e abra novamente o FUTSCORES.");
  }
  async function refresh(localGeneration) {
    registration = null; config = null; subscription = null; controls();
    if (ios() && !installed()) {
      show("No iPhone ou iPad, instale o FUTSCORES na tela de início e abra pelo ícone para ativar as notificações.","warning");
      return;
    }
    if (!supported()) {
      show("Este navegador não oferece notificações push. Os avisos dentro do site continuam disponíveis.","warning");
      return;
    }
    busy = true; controls(); show("Verificando este dispositivo…");
    try {
      const reg = await findRegistration();
      const sub = await reg.pushManager.getSubscription();
      const result = await request("status",{endpoint:sub?.endpoint || null});
      if (localGeneration !== generation) return;
      registration = reg; subscription = sub; config = result;
      if (Notification.permission === "denied") {
        show("Notificações bloqueadas. Libere a permissão nas configurações do navegador ou do celular.","warning");
      } else if (!config.configured) {
        show("As notificações push ainda não foram configuradas pela administração.","warning");
      } else if (config.enabled && Notification.permission === "granted") {
        show("Ativadas neste dispositivo. Você pode enviar uma notificação de teste.","success");
      } else {
        show("Desativadas. Ative para receber avisos mesmo com o site fechado.");
      }
    } catch (err) {
      if (localGeneration === generation) show(err.message || "Não foi possível verificar as notificações.","warning");
    } finally { if (localGeneration === generation) { busy = false; controls(); } }
  }
  async function activate() {
    if (busy || !registration || !config?.configured) return;
    busy = true; controls(); show("Aguardando autorização…");
    const localGeneration = generation;
    let created = false, sub = subscription;
    try {
      // subscribe() is invoked from the explicit tap; the browser supplies its own permission prompt.
      const expected = keyBytes(config.publicKey);
      if (sub && sub.options?.applicationServerKey) {
        const old = new Uint8Array(sub.options.applicationServerKey);
        if (old.length !== expected.length || old.some((byte,i) => byte !== expected[i])) {
          throw new Error("A chave de notificações mudou. Desative e depois ative novamente neste dispositivo.");
        }
      }
      if (!sub) { sub = await registration.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:expected}); created = true; }
      if (localGeneration !== generation) { if (created) await sub.unsubscribe(); return; }
      if (Notification.permission !== "granted") throw new Error("Permissão não concedida.");
      const data = sub.toJSON();
      await request("subscribe",{endpoint:sub.endpoint,keys:data.keys});
      if (localGeneration !== generation) return;
      subscription = sub;
      config.enabled = true;
      show("Notificações ativadas! Envie um teste para conferir.","success");
    } catch (err) {
      if (created && sub) { try { await sub.unsubscribe(); } catch (_) {} }
      if (localGeneration === generation) show(Notification.permission === "denied" ?
        "Permissão bloqueada. Altere nas configurações do dispositivo." :
        (err.name === "NotAllowedError" ? "Permissão não concedida. Você pode tentar novamente." : err.message || "Não foi possível ativar."),"warning");
    } finally { if (localGeneration === generation) { busy = false; controls(); } }
  }
  async function deactivate() {
    if (busy) return;
    busy = true; controls();
    try {
      await request("unsubscribe");
      if (config) config.enabled = false;
      if (subscription) { try { await subscription.unsubscribe(); } catch (_) {} }
      subscription = null;
      try { for (const notice of await registration?.getNotifications() || []) notice.close(); } catch (_) {}
      show("Notificações desativadas neste dispositivo.","success");
    } catch (err) { show(err.message,"warning"); }
    finally { busy = false; controls(); }
  }
  async function sendTest() {
    if (busy || !config?.enabled || !subscription) return;
    busy = true; controls(); show("Enviando notificação de teste…");
    try {
      await request("test",{endpoint:subscription.endpoint});
      show("Teste enviado ao serviço de notificações. Confira os avisos do celular.","success");
    } catch (err) { show(err.message,"warning"); }
    finally { busy = false; controls(); }
  }
  function open() {
    if (dialog.open) return;
    dialog.showModal();
    void refresh(++generation);
  }
  document.addEventListener("click", event => {
    const target = event.target?.closest?.("[data-push-settings]");
    if (target) { event.preventDefault(); open(); }
  });
  enable.addEventListener("click", () => void activate());
  disable.addEventListener("click", () => void deactivate());
  test.addEventListener("click", () => void sendTest());
  dialog.querySelector("[data-push-close]").addEventListener("click", () => { if (!busy) dialog.close(); });
  dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  window.futscoresPush = { onLogout() {
    generation++; busy = false; config = null; subscription = null;
    if (dialog.open) dialog.close();
    if ("serviceWorker" in navigator) navigator.serviceWorker.getRegistration("/").then(async reg => {
      for (const notice of await reg?.getNotifications() || []) notice.close();
    }).catch(() => {});
  }};
})();
