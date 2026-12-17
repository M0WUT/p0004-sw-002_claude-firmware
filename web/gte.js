// The standard top bar, and the JSON API, for every page an Instrument serves
// (issue #35). An Application's page includes it with
//   <script src="/gte.js"></script>
// and calls GTE.bar() once. See GTE.api() for the API, and GTE.channelColour()
// for the Channel Colours.
"use strict";

var GTE = (() => {
  const POLL_MS = 1000;
  const TIMEOUT_MS = 5000;
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

  // Why the API refused something; `status` is the HTTP status.
  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }

  // The Instrument has few sockets and refuses connections while they are all
  // in use, so each page makes one request at a time, and tries again.
  let queue = Promise.resolve();
  function inTurn(job) {
    const result = queue.then(job);
    queue = result.catch(() => {});
    return result;
  }

  async function attempt(path, options, tries) {
    for (let n = 1; ; n++) {
      const abort = new AbortController();
      const timer = setTimeout(() => abort.abort(), TIMEOUT_MS);
      try {
        const reply = await fetch(path, {...options, signal: abort.signal});
        return {reply, body: await reply.json()};
      } catch (e) {
        if (n >= tries) throw new ApiError(0, "No contact with the Instrument");
        await sleep(100 * n + 100 * Math.random());
      } finally {
        clearTimeout(timer);
      }
    }
  }

  // GTE.api("/api/summary") reads; GTE.api("/api/config", {...}) writes.
  // Rejects with an ApiError. A write is sent once, unless it is safe to send
  // `again` when the reply never came.
  function api(path, body, {again = body === undefined} = {}) {
    const options = body === undefined ? {cache: "no-store"} : {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    };
    return inTurn(async () => {
      const {reply, body: got} = await attempt(path, options, again ? 4 : 1);
      if (!reply.ok) throw new ApiError(reply.status, got.error || "Refused");
      return got;
    });
  }

  function goToLogin() {
    location.href = "/login";
  }

  // el("a", {href: "/", class: "x"}, "text", child, ...). Text is always text.
  function el(tag, attributes = {}, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attributes)) {
      if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (v !== false && v !== null) e.setAttribute(k, v === true ? "" : v);
    }
    e.append(...children);
    return e;
  }

  // Runs job() about once a second while the page is visible.
  function poll(job) {
    (async () => {
      for (;;) {
        if (!document.hidden) {
          try {
            await job();
          } catch (e) { /* the next one may work; the bar says so */ }
        }
        await sleep(POLL_MS);
      }
    })();
  }

  const STYLE = `
.gte-bar{display:flex;flex-wrap:wrap;gap:8px 20px;align-items:center;
 background:#444;color:#fff;padding:10px 16px;font-family:Arial,sans-serif;
 border-bottom:2px solid #e1970c}
.gte-bar a{color:#fff}
.gte-bar .gte-name{font-weight:bold;font-size:1.2rem;margin-right:auto;
 overflow-wrap:anywhere}
.gte-bar .gte-links{display:flex;flex-wrap:wrap;justify-content:flex-end;
 gap:8px 20px;align-items:center;margin-left:auto}
.gte-bar .gte-links a{white-space:nowrap}
.gte-bar .gte-warnings.gte-active{background:#e1970c;color:#000;
 padding:4px 10px;border-radius:4px;font-weight:bold}
.gte-banner{background:#e1970c;color:#000;padding:8px 16px;
 font-family:Arial,sans-serif}
.gte-banner.gte-lost{background:#a00;color:#fff}
.gte-banner.gte-operations{background:#2a2a2a;color:#fff;display:flex;
 flex-wrap:wrap;gap:6px 16px;align-items:center}
.gte-operations .gte-operation{overflow-wrap:anywhere}
.gte-banner button{margin-left:12px;padding:4px 12px}
.gte-bar [hidden],.gte-banner[hidden],.gte-banner [hidden]{display:none}`;

  // The Channel Colours (issue #89), the LCD's: Channel 1 to 8. Each is also
  // the CSS variable --gte-channel-<n>, set on every page that loads this file.
  const CHANNEL_COLOURS = ["#e1970c", "#03a9f4", "#8bc34a", "#e91e63",
                           "#ffeb3b", "#9c27b0", "#1de9b6", "#3f51b5"];
  // Any Channel may be used; numbers outside 1 to 8 wrap round (9 is 1, 0 is 8).
  function channelColour(channel) {
    const n = CHANNEL_COLOURS.length;
    return CHANNEL_COLOURS[(((channel - 1) % n) + n) % n];
  }
  document.head.append(el("style", {}, `:root{${CHANNEL_COLOURS.map(
      (c, i) => `--gte-channel-${i + 1}:${c}`).join(";")}}`));

  const listeners = [];

  // Called with each /api/summary, about once a second.
  function onSummary(listener) {
    listeners.push(listener);
  }

  async function reboot() {
    if (!confirm("Restart the Instrument?")) return;
    try {
      await api("/api/reboot", {});
    } catch (e) {
      if (e.status === 401) goToLogin();
      else if (e.status) alert(e.message);
    }
  }

  // Tear down every Pending Operation that can be cancelled (issue #72).
  async function abortOperations() {
    if (!confirm("Abort the operations in progress?")) return;
    try {
      await api("/api/abort", {});
    } catch (e) {
      if (e.status === 401) goToLogin();
      else if (e.status) alert(e.message);
    }
  }

  // The strip of Pending Operations: one item each, with Abort while any can be
  // cancelled.
  function showOperations(strip, list, abort, operations) {
    const text = operations.map((o) =>
        o.progress === null ? o.name : `${o.name} ${o.progress} %`);
    if (strip.dataset.shown !== JSON.stringify(text)) {
      strip.dataset.shown = JSON.stringify(text);
      list.replaceChildren(...text.map((t) => el("span", {class: "gte-operation"}, t)));
    }
    strip.hidden = operations.length === 0;
    abort.hidden = !operations.some((o) => o.abortable);
  }

  let barShown = false;
  function bar() {
    if (barShown) return;
    barShown = true;
    const name = el("span", {class: "gte-name", id: "gte-name"});
    const warnings =
        el("a", {class: "gte-warnings", id: "gte-warnings", href: "/config#warnings"});
    const settings = el("a", {id: "gte-settings", href: "/config"}, "Settings");
    const restart = el("div", {class: "gte-banner", id: "gte-restart", hidden: true},
        "A change needs a restart to take effect.",
        el("button", {onclick: reboot}, "Reboot"));
    const lost = el("div", {class: "gte-banner gte-lost", id: "gte-lost", hidden: true},
        "No contact with the Instrument. Trying again...");
    const operationList = el("span", {id: "gte-operation-list"});
    const abort = el("button", {id: "gte-abort", hidden: true, onclick: abortOperations},
        "Abort");
    const operations = el("div",
        {class: "gte-banner gte-operations", id: "gte-operations", hidden: true},
        operationList, abort);
    document.head.append(el("style", {}, STYLE));
    // Warnings and Settings are one item, so they wrap together, below the name,
    // when the bar is too narrow for all three (issue #91).
    const links = el("span", {class: "gte-links"}, warnings, settings);
    document.body.prepend(
        el("header", {class: "gte-bar"}, name, links), lost, operations, restart);
    poll(async () => {
      let s;
      try {
        s = await api("/api/summary");
      } catch (e) {
        lost.hidden = false;
        throw e;
      }
      lost.hidden = true;
      name.textContent = s.instrument;
      warnings.textContent =
          s.warnings === 1 ? "1 Warning" : `${s.warnings} Warnings`;
      warnings.classList.toggle("gte-active", s.warnings > 0);
      restart.hidden = !s.restartRequired;
      showOperations(operations, operationList, abort, s.operations || []);
      for (const listener of listeners) listener(s);
    });
  }

  return {api, ApiError, bar, channelColour, el, goToLogin, onSummary, poll, reboot,
          sleep};
})();
