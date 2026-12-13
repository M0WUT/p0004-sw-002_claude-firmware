// /config: one tab per Service, then the fixed pages. The design is sw-001's.
"use strict";

(() => {
  const {api, el} = GTE;
  const HISTORY = 600;  // points kept per chart, in this browser only
  const NOTE_MS = 5000;
  const tabs = document.getElementById("tabs");
  const panel = document.getElementById("panel");

  let services = [];
  let page = null;  // the one shown: {key, label, show, refresh}
  const history = new Map();  // "service/id" -> [[times], [values]]

  // An action: shows why it failed, or the login page.
  async function act(job, note) {
    try {
      await job();
    } catch (e) {
      if (e.status === 401) GTE.goToLogin();
      else if (note) showNote(note, e.message, true);
      else alert(e.message);
    }
  }

  const noteTimers = new WeakMap();
  function showNote(note, text, isError = false) {
    clearTimeout(noteTimers.get(note));
    note.textContent = text;
    note.className = isError ? "note error" : "note";
    if (!isError) {
      noteTimers.set(note, setTimeout(() => { note.textContent = ""; }, NOTE_MS));
    }
  }

  // ---------------------------------------------------- Config Parameters

  function shown(p) {
    if (p.secret) return p.set ? "Set" : "Not set";
    if (p.type === "boolean") return p.value ? "ON" : "OFF";
    const text = p.type === "float" && p.value !== null
        ? p.value.toFixed(p.decimals) : String(p.value);
    return p.unit ? `${text} ${p.unit}` : text;
  }

  function editor(p) {
    switch (p.type) {
      case "boolean": {
        const e = el("input", {type: "checkbox"});
        e.checked = p.value;
        return e;
      }
      case "enum": {
        const e = el("select", {}, ...p.options.map((o) => el("option", {}, o)));
        e.value = p.value;
        return e;
      }
      case "colour": {
        const e = el("input", {type: "color"});
        e.value = p.value.toLowerCase();  // the picker takes lower case only
        return e;
      }
      case "integer":
      case "float": {
        // step="any": the Instrument checks the step, and says why.
        const e = el("input", {type: "number", min: p.min, max: p.max, step: "any"});
        e.value = p.type === "float" && p.value !== null
            ? p.value.toFixed(p.decimals) : p.value;
        return e;
      }
      default: {
        const e = el("input", {
          type: p.secret ? "password" : "text",
          autocomplete: p.secret ? "new-password" : "off",
          maxlength: p.maxLength || 15,
        });
        e.value = p.secret ? "" : p.value;
        return e;
      }
    }
  }

  // A Colour Parameter's presets: the eight Channel Colours, named Colour 1 to
  // Colour 8. Choosing one sets the picker; Update saves it.
  function swatches(input) {
    return el("span", {class: "swatches"}, ...Array.from({length: 8}, (_, i) => {
      const colour = GTE.channelColour(i + 1);
      const name = `Colour ${i + 1}`;
      return el("button", {
        class: "swatch", type: "button", title: name, "aria-label": name,
        style: `background:${colour}`,
        onclick: () => { input.value = colour; },
      });
    }));
  }

  function limits(p) {
    const parts = [];
    if (p.type === "integer" || p.type === "float") {
      const unit = p.unit ? ` ${p.unit}` : "";
      parts.push(`${p.min.toFixed(p.decimals)} to ${p.max.toFixed(p.decimals)}${unit}`);
      if (p.type === "float" || p.step !== 1) parts.push(`step ${p.step}`);
    } else if (p.type === "text") {
      parts.push(`up to ${p.maxLength} characters`);
    }
    if (p.apply === "reset") parts.push("needs a restart");
    return parts.join(", ");
  }

  function configRow(service, p) {
    const current = el("td", {class: "current"}, shown(p));
    const input = editor(p);
    input.setAttribute("aria-label", p.label);
    const note = el("span", {class: "note"});
    const update = el("button", {class: "update"}, "Update");
    update.addEventListener("click", () => act(async () => {
      if (!input.checkValidity()) {
        input.reportValidity();
        return;
      }
      const text = input.value.trim();
      const value = p.type === "boolean" ? input.checked
          : p.type === "integer" || p.type === "float" ? text : input.value;
      if (p.id === "password" && service.name === "WEB" && !value) {
        showNote(note, "Type the new password", true);
        return;
      }
      update.disabled = true;
      showNote(note, "Updating...");
      try {
        const r = await api("/api/config", {service: service.service, id: p.id, value},
            {again: true});
        Object.assign(p, p.secret ? {set: r.set} : {value: r.value});
        current.textContent = shown(p);
        if (p.secret) input.value = "";
        showNote(note, r.message);
      } finally {
        update.disabled = false;
      }
    }, note));
    return el("tr", {"data-id": p.id},
        el("td", {class: "label"}, p.label, el("span", {class: "limits"}, limits(p))),
        current,
        el("td", {class: "new"}, input, ...(p.type === "colour" ? [swatches(input)] : []), note),
        el("td", {}, update));
  }

  function configColumn(service) {
    const defaults = el("button", {class: "defaults", onclick: () => act(async () => {
      if (!confirm(`Set every ${service.label} parameter to its default?`)) return;
      await api("/api/defaults", {service: service.service}, {again: true});
      await loadServices();
      await showPage();
    })}, "Reset to defaults");
    return el("div", {class: "column config-column"},
        el("h2", {}, "Configuration"),
        el("table", {},
            el("thead", {}, el("tr", {}, ...["Parameter", "Current", "New value", ""]
                .map((t) => el("th", {}, t)))),
            el("tbody", {}, ...service.config.map((p) => configRow(service, p)))),
        el("div", {class: "actions"}, defaults));
  }

  // -------------------------------------------------------- Status Values

  const isNumeric = (v) => v.type === "integer" || v.type === "float";
  const display = (v) => v.type === "text" ? v.value : v.display;

  function remember(service, v, now) {
    const key = `${service.service}/${v.id}`;
    if (!history.has(key)) history.set(key, [[], []]);
    const points = history.get(key);
    points[0].push(now);
    points[1].push(v.value);
    if (points[0].length > HISTORY) points.forEach((p) => p.shift());
    return points;
  }

  function chart(place, v, points) {
    const integers = v.type === "integer";
    return new uPlot({
      width: Math.max(160, place.clientWidth || 220),
      height: 110,
      padding: [8, 8, 0, 0],
      legend: {show: false},
      cursor: {show: false},
      series: [{}, {stroke: "#e1970c", width: 2, points: {show: false}}],
      axes: [{size: 28, space: 70}, {
        size: 62,
        space: 25,
        incrs: integers ? [1, 2, 5, 10, 20, 50, 100, 200, 500, 1e3, 2e3, 5e3, 1e4, 1e5,
                           1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12] : undefined,
        values: (u, ticks) => ticks.map((t) => Math.abs(t) >= 1e5
            ? t.toExponential(1) : String(+t.toPrecision(6))),
      }],
    }, points, place);
  }

  function statusColumn(service) {
    const body = el("tbody");
    const rows = new Map();
    const column = el("div", {class: "column status-column"},
        el("h2", {}, "Status"), el("table", {class: "status-table"}, body));
    const update = (values) => {
      const now = Date.now() / 1000;
      for (const v of values) {
        let row = rows.get(v.id);
        if (!row) {
          const value = el("div", {class: "current"});
          const place = isNumeric(v) ? el("div", {class: "chart"}) : null;
          const cell = el("td", {}, value, ...(place ? [place] : []));
          body.append(el("tr", {"data-id": v.id}, el("td", {class: "label"}, v.label), cell));
          row = {value, place, plot: null};
          rows.set(v.id, row);
        }
        const text = display(v);
        if (row.value.textContent !== text) row.value.textContent = text;
        if (!row.place) continue;
        const points = remember(service, v, now);
        row.place.dataset.points = points[0].length;
        if (row.plot) row.plot.setData(points);
        else if (row.place.isConnected) row.plot = chart(row.place, v, points);
      }
    };
    return {column, update};
  }

  function servicePage(service) {
    let update = () => {};
    return {
      key: `service-${service.service}`,
      label: service.label,
      // The values as they are now: SCPI or the front panel may have set them.
      async load() {
        const now = (await api("/api/services")).services;
        const found = now.find((s) => s.service === service.service);
        if (found) service.config = found.config;
      },
      show() {
        const status = statusColumn(service);
        update = status.update;
        panel.replaceChildren(
            el("div", {class: "service-layout"}, configColumn(service), status.column));
      },
      async refresh() {
        const r = await api(`/api/status?service=${service.service}`);
        update(r.status);
      },
    };
  }

  // ------------------------------------------------------------- Warnings

  function warningsPage() {
    const body = el("tbody");
    const none = el("p", {id: "no-warnings"}, "No active Warnings");
    let drawn = "";
    const clear = (what) => act(async () => {
      await api("/api/warnings/clear", what, {again: true});
      await page.refresh();
    });
    return {
      key: "warnings",
      label: "Warnings",
      show() {
        drawn = "";
        body.replaceChildren();
        panel.replaceChildren(el("h2", {}, "Warnings"),
            el("div", {class: "column"}, el("table", {id: "warnings"}, body)), none,
            el("div", {class: "actions"},
                el("button", {id: "clear-all", onclick: () => clear({all: true})},
                    "Clear all")));
      },
      async refresh() {
        const {warnings} = await api("/api/warnings");
        none.hidden = warnings.length > 0;
        if (JSON.stringify(warnings) === drawn) return;  // keeps the buttons still
        drawn = JSON.stringify(warnings);
        body.replaceChildren(...warnings.map((w) => el("tr", {"data-code": w.code},
            el("td", {class: "label"}, String(w.code)),
            el("td", {}, w.supplementary ? `${w.message}: ${w.supplementary}` : w.message,
                el("span", {class: "limits"}, `${w.source}, ${w.time}`)),
            el("td", {}, el("button", {onclick: () => clear({code: w.code})}, "Clear")))));
      },
    };
  }

  // ---------------------------------------------------------------- Files

  const bytes = (n) => {
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let u = 0;
    for (; n >= 1024 && u < units.length - 1; u++) n /= 1024;
    return u ? `${n.toFixed(1)} ${units[u]}` : `${n} B`;
  };
  const STATES = {
    absent: "Not fitted",
    mounting: "Starting up",
    gte: "Ready",
    pc: "Passed through to the PC",
    releasing: "Waiting for the PC to finish writing",
    formatting: "Being formatted",
    unusable: "Unusable",
  };

  function filesPage() {
    let views = {};

    // The folder shown of one Volume.
    function browser(id) {
      const place = el("div", {class: "column files", "data-volume": id});
      let path = "";
      async function open(next) {
        path = next;
        try {
          const query = new URLSearchParams({volume: id, path});
          draw((await api(`/api/files?${query}`)).entries);
        } catch (e) {
          if (e.status === 401) GTE.goToLogin();
          place.replaceChildren(el("p", {class: "note error"}, e.message));
        }
      }
      function draw(entries) {
        entries.sort((a, b) => b.directory - a.directory || a.name.localeCompare(b.name));
        const row = (name, size, target) => el("tr", {"data-name": name},
            el("td", {}, target), el("td", {}, size));
        const inside = (name) => path ? `${path}/${name}` : name;
        const rows = entries.map((e) => {
          if (e.directory) {
            return row(e.name, "", el("button", {class: "folder",
              onclick: () => open(inside(e.name))}, `${e.name}/`));
          }
          const query = new URLSearchParams({volume: id, path: inside(e.name)});
          return row(e.name, bytes(e.size),
              el("a", {href: `/api/file?${query}`, download: e.name}, e.name));
        });
        if (path) {
          rows.unshift(row("..", "", el("button", {class: "folder",
            onclick: () => open(path.split("/").slice(0, -1).join("/"))}, "Up")));
        }
        place.replaceChildren(el("p", {class: "path"}, `/${path}`),
            el("table", {}, el("tbody", {}, ...rows)),
            el("button", {class: "reload", onclick: () => open(path)}, "Refresh"));
      }
      return {place, open: () => open(path), top: () => open("")};
    }

    function volumeView(v, service) {
      const state = el("span", {class: "current state"});
      const space = el("span", {class: "space"});
      const logging = el("p", {class: "logging", hidden: true},
          "Application Logging is writing to it");
      const note = el("span", {class: "note"});
      const access = el("input", {type: "checkbox", class: "pc-access",
        "aria-label": `${v.label} PC Access`});
      const format = el("button", {class: "format"}, "Format");
      const progress = el("progress", {max: 100, hidden: true});
      const files = browser(v.id);
      let was = null;
      access.addEventListener("change", () => act(async () => {
        const on = access.checked;
        access.checked = !on;  // until the Instrument says so
        if (on && !confirm(`Pass the ${v.label} through to the PC? Until it is switched ` +
            "off, nothing is logged to it: no Warnings, no errors.")) return;
        await api("/api/config", {service, id: v.pcAccessId, value: on}, {again: true});
        await page.refresh();
      }, note));
      format.addEventListener("click", () => act(async () => {
        if (!confirm(`Format the ${v.label}? Every file on it will be erased.`)) return;
        await api("/api/format", {volume: v.id, confirm: "ERASE"});
        await page.refresh();
      }, note));
      const section = el("section", {class: "volume", "data-volume": v.id},
          el("h2", {}, v.label), el("p", {}, state, " ", space), logging,
          el("div", {class: "actions"}, el("label", {}, access, " PC Access"), format,
              progress), note, files.place);
      const update = (now) => {
        state.textContent = now.reason ? `${STATES[now.state]}: ${now.reason}`
            : STATES[now.state];
        space.textContent = now.bytesTotal
            ? `${bytes(now.bytesUsed)} used of ${bytes(now.bytesTotal)}` : "";
        logging.hidden = !now.logging;
        access.checked = now.pcAccess;
        format.hidden = !now.canFormat;
        progress.hidden = now.format !== "running";
        progress.value = now.formatPercent;
        if (was && was.format === "running" && now.format !== "running") {
          showNote(note, now.format === "ok" ? "Formatted" : "Format failed",
              now.format !== "ok");
        }
        if (!was || was.state !== now.state) {
          files.place.hidden = now.state === "absent";
          if (now.state === "gte" && !was) files.open();
          else if (now.state !== "absent") files.top();
        }
        was = now;
      };
      return {section, update};
    }

    return {
      key: "files",
      label: "Files",
      show() {
        views = {};
        panel.replaceChildren(el("h2", {}, "Files"));
      },
      async refresh() {
        const {service, volumes} = await api("/api/volumes");
        for (const v of volumes) {
          if (!views[v.id]) {
            views[v.id] = volumeView(v, service);
            panel.append(views[v.id].section);
          }
          views[v.id].update(v);
        }
      },
    };
  }

  // --------------------------------------------------------------- System

  function systemPage() {
    const body = el("tbody");
    const note = el("span", {class: "note"});
    const restart = (path, question, body_) => act(async () => {
      if (!confirm(question)) return;
      await api(path, body_);
      showNote(note, "Restarting...");
    }, note);
    const NAMES = {
      instrument: "Instrument",
      instrumentVersion: "Instrument version",
      coreVersion: "GTE Core version",
      built: "Built",
      environment: "Environment",
      serial: "Serial number",
      mac: "MAC address",
    };
    return {
      key: "system",
      label: "System",
      show() {
        panel.replaceChildren(el("h2", {}, "System"),
            el("table", {id: "system"}, body),
            el("div", {class: "actions"},
                el("button", {id: "reboot", onclick: () => restart("/api/reboot",
                    "Restart the Instrument?", {})}, "Reboot"),
                el("button", {id: "factory-reset", onclick: () =>
                  restart("/api/factory-reset", "Factory Reset: every Config Parameter of " +
                      "every Service returns to its default, and so does the web password. " +
                      "Continue?", {confirm: "ERASE"})}, "Factory Reset"),
                el("button", {id: "logout", onclick: () => act(async () => {
                  await api("/api/logout", {});
                  GTE.goToLogin();
                })}, "Log out")), note);
      },
      async refresh() {
        const s = await api("/api/system");
        const rows = Object.entries(s).map(([k, v]) => [k, NAMES[k] || k, v]);
        // The Boards: CORE's Status Values that aren't above.
        const core = (await api("/api/status?service=0")).status;
        for (const v of core)
          if (/Board/.test(v.id)) rows.push([v.id, v.label, display(v)]);
        body.replaceChildren(...rows.map(([k, label, v]) => el("tr", {"data-id": k},
            el("td", {class: "label"}, label), el("td", {}, v))));
      },
    };
  }

  // ----------------------------------------------------------------- tabs

  let pages = [];

  async function loadServices() {
    services = (await api("/api/services")).services;
    pages = [...services.map(servicePage), warningsPage(), filesPage(), systemPage()];
    tabs.replaceChildren(...pages.map((p) => el("button", {
      class: "tab",
      "data-key": p.key,
      onclick: () => { location.hash = p.key; },
    }, p.label)));
  }

  let choice = null;  // the last page asked for
  async function showPage() {
    const key = location.hash.slice(1);
    const wanted = pages.find((p) => p.key === key) || pages[0];
    choice = wanted;
    if (wanted.load) await wanted.load().catch(() => {});  // else as last seen
    if (choice !== wanted) return;
    page = wanted;
    for (const t of tabs.children)
      t.classList.toggle("active", t.dataset.key === page.key);
    page.show();
    refreshNow();
  }

  function refreshNow() {
    const now = page;
    return now.refresh().catch((e) => {
      if (e.status) console.warn(e.message);
    });
  }

  async function start() {
    GTE.bar();
    for (;;) {
      try {
        await loadServices();
        break;
      } catch (e) {
        await GTE.sleep(1000);
      }
    }
    await showPage();
    window.addEventListener("hashchange", showPage);
    GTE.onSummary((s) => {
      if (!s.loggedIn) GTE.goToLogin();  // the session has ended
    });
    GTE.poll(() => page && page.refresh());
  }

  start();
})();
