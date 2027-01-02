// Notifications on this device. The switch is per browser, and the list of devices is kept by Resonance.
const pushAble = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const pushChoice = () => ({ words: localStorage.pushWords === "1", replies: localStorage.pushReplies !== "0" });
async function pushNow() {
  const worker = pushAble && (await navigator.serviceWorker.getRegistration("/"));
  return worker ? worker.pushManager.getSubscription() : null;
}
async function pushOn() {
  if ((await Notification.requestPermission()) !== "granted") throw Error("This browser blocks notifications from Resonance. Allow them beside the address bar.");
  const { key } = await api("push");
  await navigator.serviceWorker.register("/sw.js");
  const worker = await navigator.serviceWorker.ready,
    raw = Uint8Array.from(atob(key.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
  let sub = await worker.pushManager.getSubscription();
  // One made for another Resonance, or before its key changed, would never arrive.
  if (sub && String(new Uint8Array(sub.options.applicationServerKey)) !== String(raw)) {
    await sub.unsubscribe();
    sub = null;
  }
  sub ||= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: raw });
  await api("push", { action: "on", ...sub.toJSON(), ...pushChoice() });
}
// Signing in again gives this device a new sign-in, and its notifications belong to that.
async function pushAgain() {
  const sub = await pushNow();
  if (sub && Notification.permission === "granted") await api("push", { action: "on", ...sub.toJSON(), ...pushChoice() });
}
async function showPush() {
  const box = $("#set-push");
  if (!box) return;
  const on = Boolean(await pushNow()) && Notification.permission === "granted",
    choice = pushChoice(),
    why = pushAble ? "" : isSecureContext ? "This browser cannot show notifications. On an iPhone or iPad, add Resonance to the home screen first and open it from there." : "Browsers allow this only over HTTPS or on the computer Resonance runs on.";
  box.innerHTML = `<h2>Notifications on this device</h2><p>${why || "Be told when an agent answers or needs you, also while Resonance is closed. They travel encrypted through your browser maker's service."}</p>
 ${why ? "" : `<label class="check"><input type="checkbox" data-push="replies" ${choice.replies ? "checked" : ""}><span>Also for answers, not only when I am needed</span></label>
 <label class="check"><input type="checkbox" data-push="words" ${choice.words ? "checked" : ""}><span>Show who it is and what was said<small>Off: only that something happened.</small></span></label>
 <div class="row"><button type="button" class="${on ? "" : "primary"}" data-push="${on ? "off" : "on"}">${on ? "Turn off" : "Turn on"}</button>${on ? '<button type="button" data-push="test">Send a test</button>' : ""}</div>`}`;
}
async function changePush(what, field) {
  const sub = await pushNow();
  if (what === "on") await pushOn();
  else if (what === "off") {
    await api("push", { action: "off", endpoint: sub?.endpoint });
    await sub?.unsubscribe();
  } else if (what === "test") await api("push", { action: "test", endpoint: sub.endpoint });
  else {
    localStorage[what === "words" ? "pushWords" : "pushReplies"] = field.checked ? "1" : "0";
    await pushAgain();
  }
  if (["on", "off"].includes(what)) await showPush();
  notice({ on: "Notifications are on", off: "Notifications are off", test: "Sent" }[what] || "Saved");
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("button[data-push]");
  if (!button) return;
  button.disabled = true;
  await changePush(button.dataset.push).catch((err) => notice(err.message));
  button.disabled = false;
});
document.addEventListener("change", (e) => {
  if (e.target.matches("input[data-push]")) changePush(e.target.dataset.push, e.target).catch((err) => notice(err.message));
});
if (pushAble) navigator.serviceWorker.addEventListener("message", (e) => typeof e.data?.place === "string" && goTo(e.data.place).catch((err) => notice(err.message)));
