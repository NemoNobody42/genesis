// Report a problem: the owner reads and edits the whole text, then submits it on GitHub.
const pageErrors = [];
function keepError(text, file, line) {
  pageErrors.push(`${text}${file ? ` (${String(file).split("/").pop().split("?")[0]}:${line})` : ""}`);
  if (pageErrors.length > 8) pageErrors.shift();
}
addEventListener("error", (e) => e.message && keepError(e.message, e.filename, e.lineno));
addEventListener("unhandledrejection", (e) => keepError(e.reason?.message || "Unhandled rejection"));
function browserName() {
  const agent = navigator.userAgent;
  const [, name, version] = agent.match(/(Edg|OPR|Firefox|Chrome|Version)\/(\d+)/g)?.pop()?.match(/(.+)\/(\d+)/) || [];
  return name ? `${{ Edg: "Edge", OPR: "Opera", Version: "Safari" }[name] || name} ${version}, ${innerWidth} by ${innerHeight}` : "";
}
async function openReport() {
  const list = endpoints.endpoints.filter((e) => e.enabled);
  const { details, url } = await api("report", {
    errors: pageErrors,
    browser: browserName(),
    servers: [list.filter((e) => e.status === "Connected").length, list.length],
  });
  modal.innerHTML = `<form id="report"><h2>Report a problem</h2>
 <p>This opens a new issue on GitHub with your report filled in. You submit it there, with your own GitHub account. <strong>Anyone can read it</strong>, so leave out anything private.</p>
 <label>Title<input name="title" required maxlength="120" placeholder="Say what went wrong in one line"></label>
 <label>What happened, and what did you expect?<textarea name="story" required rows="5" maxlength="3000"></textarea></label>
 <label>Technical details. Edit or clear them as you like.<textarea name="details" rows="8" maxlength="3000" spellcheck="false">${esc(details)}</textarea></label>
 <p class="warn" role="alert" hidden></p>
 <div class="row finish">${btn("close", "Cancel")}<button type="button" data-report-copy>Copy report</button><button class="primary">Continue on GitHub</button></div></form>`;
  const form = $("#report");
  const text = () => {
    const extra = form.elements.details.value.trim();
    // A longer run of backticks than any inside keeps the details in their block.
    const fence = "`".repeat(Math.max(3, ...(extra.match(/`+/g) || []).map((s) => s.length + 1)));
    return form.elements.story.value.trim() + (extra ? `\n\n**Technical details**\n\n${fence}text\n${extra}\n${fence}` : "");
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${form.elements.title.value.trim()}\n\n${text()}`.trim());
      return true;
    } catch {
      return false;
    }
  };
  form.querySelector("[data-report-copy]").onclick = async (e) => {
    e.target.textContent = (await copy()) ? "Copied" : "Could not copy";
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const query = (body) => `${url}?title=${encodeURIComponent(form.elements.title.value.trim())}&body=${encodeURIComponent(body)}`;
    let target = query(text());
    // GitHub refuses very long addresses, so a long report goes by clipboard.
    if (target.length > 7500) {
      if (!(await copy())) {
        const warn = form.querySelector(".warn");
        warn.hidden = false;
        warn.textContent = "This report is too long to fill in on GitHub. Please shorten it.";
        return;
      }
      target = query("The report was copied. Paste it here.");
    }
    open(target, "_blank", "noopener,noreferrer");
    modal.close();
  });
  modal.showModal();
  form.elements.title.focus();
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-report]")) openReport().catch((err) => notice(err.message));
});
