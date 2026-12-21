// Documents and amounts come from the replay at the selected time.
const $ = selector => document.querySelector(selector);
const main = $("#main");
const dialog = $("#detail");
const paths = {
  database: '<ellipse cx="12" cy="5" rx="9" ry="3.7"/><path d="M3 5v14c0 5 18 5 18 0V5M3 12c0 5 18 5 18 0"/>',
  prev: '<path d="M6 5v14 M19 5 9 12l10 7Z"/>',
  next: '<path d="M18 5v14 M5 5l10 7-10 7Z"/>',
  play: '<path d="M6 3v18l14-9Z" fill="currentColor"/>',
  pause: '<path d="M8 4v16M16 4v16" stroke-width="4"/>',
  close: '<path d="m5 5 14 14M5 19 19 5"/>',
  down: '<path d="m4 9 8 8 8-8"/>',
  clock: '<circle cx="12" cy="12" r="10.5"/><path d="M12 5.5V12l4.5 2.5"/>',
  restart: '<path d="M2 4v6h6M2.5 10a10 10 0 1 1 .8 7"/>',
  link: '<path d="m9.8 14.2a4.7 4.7 0 0 0 6.9.3l4-4a5 5 0 0 0-7.1-7l-2.2 2.2M14.2 9.8a4.7 4.7 0 0 0-6.9-.3l-4 4a5 5 0 0 0 7.1 7l2.2-2.2"/>',
  file: '<path d="M5 1h9l7 7v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3a2 2 0 0 1 2-2ZM14 1v7h7"/>',
  right: '<path d="M2 12h19m-7-7 7 7-7 7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  bell: '<path d="M12 1v1.6M2 19c3-3 3-5 3-9 0-10 14-10 14 0 0 4 0 6 3 9ZM9.7 22q2.3 2 4.6 0"/>',
  note: '<circle cx="12" cy="12" r="10.5"/><path d="M12 6v7m0 4v.1"/>',
  up: '<path d="M6 10V22H2a1 1 0 0 1-1-1V11a1 1 0 0 1 1-1h4l4-5 .5-3a1.7 1.7 0 0 1 2.2-1c2.9.7 2.3 4.8 1 8H20a2.6 2.6 0 0 1 2.6 3l-1.5 7a3.5 3.5 0 0 1-3.5 3H12a15 15 0 0 1-6-1.4"/>',
};
function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-linecap="round" stroke-linejoin="round" stroke-width="1.55" aria-hidden="true">
    ${paths[name]}</svg>`;
}
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));

const escapes = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => escapes[c]);
const dateFormat = new Intl.DateTimeFormat("en-GB",
  { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const timeFormat = new Intl.DateTimeFormat("en-GB",
  { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "UTC" });
const stamp = at => `${dateFormat.format(new Date(at))}   ${timeFormat.format(new Date(at))}`;
const decisions = {
  NOTIFY_NOW: ["Notify now", "bell"], NEXT_DIGEST: ["Next digest", "clock"],
  LOG_ONLY: ["Log only", "file"], NO_RECHECK: ["No recheck", "file"],
  DUPLICATE: ["Duplicate delivery", "file"], ORIGINAL: ["Original advice", "clock"],
  EVIDENCE: ["Evidence received", "file"],
};
const label = code => decisions[code]?.[0] || String(code).replaceAll("_", " ").toLowerCase();
const views = { replay: "Replay", audit: "Audit log", digest: "Weekly digest", evaluations: "Evaluations" };
let scenarios = [];
let mode = "offline";
let state = { view: "replay", scenario: "S1", step: null };
let replay = null;
let loading;
let playing = false;
let timer;

async function api(path, body, signal) {
  const options = { signal, cache: "no-store", headers: { Accept: "application/json" } };
  if (body) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(`/api/${path}`, options);
  const data = await response.json();
  if (!response.ok || data.error) throw new Error(data.error || "Request failed. Try again.");
  return data;
}

function sourceLink(text, id) {
  if (!id || !replay?.documents.some(doc => doc.id === id)) return esc(text);
  const [before, ...rest] = text.split(id);
  if (!rest.length) return esc(text);
  return `${esc(before)}<button class="text-link" data-doc="${esc(id)}" aria-haspopup="dialog">
    ${esc(id)}</button>${esc(rest.join(id))}`;
}

function documentCard(doc, isDialog = false) {
  const reference = doc.reference_id && replay.documents.some(d => d.id === doc.reference_id);
  const heading = isDialog ? "h2" : "h3";
  return `<article class="document">
    <div class="document-head${doc.botanical ? " botanical" : ""}">
      ${doc.botanical ? '<img src="vanilla.png" alt="">' : ""}
      <p class="doc-kind">${esc(doc.kind)}</p>
      <${heading} class="doc-id${doc.id.length > 9 ? " large-id" : ""}" ${isDialog ? 'id="detail-title"' : ""}>
        ${isDialog ? esc(doc.id) : `<button data-doc="${esc(doc.id)}" title="Open document" aria-haspopup="dialog">${esc(doc.id)}</button>`}
      </${heading}>
      <p class="doc-date">${esc(doc.date)}</p>
    </div>
    ${!doc.reference ? "" : reference
      ? `<button class="reference" data-doc="${esc(doc.reference_id)}" aria-haspopup="dialog">
          ${icon("link")} ${esc(doc.reference)}</button>`
      : `<p class="reference">${icon("note")} ${esc(doc.reference)}</p>`}
    <dl class="doc-lines">
      ${doc.rows.map(row => `<div><dt>${esc(row.label)}</dt><dd>${esc(row.value)}</dd></div>`).join("")}
    </dl>
    ${doc.total ? `<div class="total"><span>${esc(doc.total.label)}</span>
      <strong>${esc(doc.total.value)}</strong></div>` : ""}
  </article>`;
}

function openDetail(html) {
  setPlaying(false);
  $("#detail-content").innerHTML = html;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  $(".close").focus({ preventScroll: true });
}

function openDocument(id) {
  const doc = replay?.documents.find(d => d.id === id);
  if (!doc) return;
  const history = replay.audit.filter(entry => entry.source_id === id);
  openDetail(documentCard(doc, true) + (history.length ? `<div class="doc-history">
    <h3>Document history</h3>
    ${history.map(item => `<p><time datetime="${esc(item.at)}">${stamp(item.at)} UTC</time>
      <strong>${esc(item.title)}</strong>${esc(item.detail)}</p>`).join("")}
  </div>` : ""));
}

function comparison(view) {
  if (!view.rows.length) return "";
  const both = Boolean(view.before_date && view.after_date);
  const wide = view.rows.some(row => row.before?.length > 15 || row.after?.length > 15);
  const heading = both ? "What changed" : view.decision === "EVIDENCE" ? "Details" : "Current figures";
  return `<table class="change${wide ? " wide-values" : ""}${view.changed ? " changed" : ""}">
    <thead><tr><th scope="col"><h2>${heading}</h2></th>
      ${both ? `<th scope="col">${esc(view.before_date)}</th>` : ""}
      <th scope="col">${esc(view.after_date || view.before_date)}</th>
    </tr></thead>
    <tbody>${view.rows.map(row => `<tr><th scope="row">${esc(row.label)}</th>
      ${both ? `<td>${esc(row.before)}</td>` : ""}<td>${esc(row.after || row.before)}</td></tr>`).join("")}</tbody>
  </table>`;
}

function renderReplay(data) {
  const v = data.view;
  const [doc, ...sources] = data.documents;
  // An invoice already links directly to its PO. Keep the cited invoice and
  // contract first, with the PO one click further down the evidence chain.
  const others = sources.filter(item => item.kind !== "Purchase order" ||
    !data.documents.some(source => source.reference_id === item.id));
  const original = v.decision === "ORIGINAL";
  const evidence = v.decision === "EVIDENCE";
  const notify = v.decision === "NOTIFY_NOW";
  const why = notify ? "Why now?" : original ? "Why this advice?" : evidence ? "Context" : "Why this decision?";
  const badge = v.needs_confirmation ? " · Needs confirmation" : v.flagged ? " · Flagged" : "";
  const symbol = v.needs_confirmation ? "note" : decisions[v.decision]?.[1] || "file";
  return `<div class="review">
    <section class="advice" aria-labelledby="headline">
      <div class="flag${notify || v.flagged ? "" : " subtle"}">
        <div class="flag-label">${icon(symbol)} <span>${esc(label(v.decision))}${badge}</span></div>
        ${v.timing ? `<span class="timing">${esc(v.timing)}</span>` : ""}
      </div>
      <h1 id="headline" class="${v.headline.length > 32 ? "long-title" : ""}">${esc(v.headline)}</h1>
      <p class="message">${sourceLink(v.message, v.source_id)}</p>
      ${comparison(v)}
      ${v.reason ? `<div class="why">
        <h2 class="section-title">${icon("clock")} ${why}</h2>
        <p>${esc(v.reason)}</p>
      </div>` : ""}
      ${data.feedback_id ? `<div class="feedback" role="group" aria-label="Was this useful?">
        <span>Was this useful?</span>
        <button data-vote="yes" aria-label="Useful" aria-pressed="${data.feedback === true}">${icon("up")}</button>
        <button data-vote="no" aria-label="Not useful" aria-pressed="${data.feedback === false}">${icon("up")}</button>
        <small role="status">${typeof data.feedback === "boolean" ? "Feedback saved" : ""}</small>
      </div>` : ""}
    </section>
    <aside class="evidence" aria-labelledby="evidence-title">
      <h2 class="section-title" id="evidence-title">${icon("link")} Linked evidence</h2>
      ${doc ? documentCard(doc) : '<p class="notice">No documents at this point in the replay.</p>'}
      ${others.length ? `<div class="sources">
        ${others.map(item => `<button class="source" data-doc="${esc(item.id)}" aria-haspopup="dialog">
          ${icon("file")} <span>${esc(item.label)}</span><span class="amount">${esc(item.summary)}</span> ${icon("right")}
        </button>`).join("")}
      </div>` : ""}
    </aside>
  </div>`;
}

async function vote(button) {
  const data = replay;
  const panel = button.closest(".feedback");
  const controls = panel.querySelectorAll("button");
  if (panel.getAttribute("aria-busy") === "true") return;
  panel.setAttribute("aria-busy", "true");
  const status = panel.querySelector("small");
  status.textContent = "Saving…";
  try {
    const result = await api("feedback", { id: data.feedback_id, useful: button.dataset.vote === "yes" });
    data.feedback = result.useful;
    for (const control of controls) {
      const selected = (control.dataset.vote === "yes") === result.useful;
      control.setAttribute("aria-pressed", String(selected));
    }
    status.textContent = "Feedback saved";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    panel.setAttribute("aria-busy", "false");
  }
}

function renderAudit(data) {
  return `<section class="ledger">
    <div class="page-title">
      <div><p class="eyebrow">${esc(data.scenario)} · ${esc(data.title)}</p><h1>Audit log</h1></div>
      <button class="outline" data-view="digest">Weekly digest ${icon("right")}</button>
    </div>
    <p class="caption">Events through ${stamp(data.at)} UTC. Open any entry to replay it.</p>
    <ol class="entries">${data.audit.map(item => `<li>
      <time datetime="${esc(item.at)}">${stamp(item.at)}<small>${esc(item.kind.replaceAll("_", " "))}</small></time>
      <div><h2>${esc(item.title)}</h2>
        <p>${esc(item.detail)}</p>
        ${data.documents.some(d => d.id === item.source_id)
          ? `<button class="text-link" data-doc="${esc(item.source_id)}" aria-haspopup="dialog">${esc(item.source_id)}</button>` : ""}
      </div>
      <button class="quiet jump" data-jump="${esc(data.scenario)}" data-step="${esc(item.step)}"
        aria-label="Replay event ${esc(item.step)}">Replay ${icon("right")}</button>
    </li>`).join("")}</ol>
  </section>`;
}

function renderDigest(data) {
  return `<section class="ledger">
    <div class="page-title">
      <div><p class="eyebrow">All scenarios · Latest events</p><h1>Weekly digest</h1></div>
      <button class="outline" data-view="audit">Back to audit log</button>
    </div>
    <p class="caption">${data.items.length ? "Updates queued for the next scheduled digest. All times are UTC." : "No updates are queued."}</p>
    <ol class="entries">${data.items.map(item => `<li>
      <time datetime="${esc(item.at)}">${stamp(item.at)}<small>${esc(item.scenario)}${item.flagged ? " · Flagged" : ""}</small></time>
      <div><h2>${esc(item.headline)}</h2><p>${esc(item.message)}</p></div>
      <button class="quiet jump" data-jump="${esc(item.scenario)}" aria-label="Replay ${esc(item.scenario)}">Replay ${icon("right")}</button>
    </li>`).join("")}</ol>
  </section>`;
}

function reportStatus(passed) {
  return `<strong class="result ${passed ? "pass" : ""}">${icon(passed ? "check" : "note")}${passed ? "Pass" : "Review"}</strong>`;
}

function renderEvaluations(data) {
  const { anchoring, metrics, cases, feedback = [] } = data;
  const engine = data.mode === "live" ? "Claude" : "Local rules";
  return `<section class="ledger evaluation">
    <div class="page-title">
      <div><p class="eyebrow">${engine} · ${stamp(data.timestamp)} UTC</p><h1>Evaluations</h1></div>
      ${data.mode === "live" ? "" : `<button id="rerun" class="outline">${icon("restart")} Run again</button>`}
    </div>
    <p class="caption">${cases.filter(c => c.passed).length} of ${cases.length} scenarios passed.
      ${data.passed ? "All targets met." : "Review the results below."}
      ${data.mode === "live" ? "" : "These results measure the offline rules."}</p>
    <table aria-label="Performance targets">
      <thead><tr><th>Metric</th><th>Result</th><th>Target</th><th>Status</th></tr></thead>
      <tbody>${metrics.map(metric => `<tr><th scope="row">${esc(metric.name)}</th>
        <td>${esc(metric.value)}</td><td>${esc(metric.target)}</td>
        <td>${reportStatus(metric.passed)}</td></tr>`).join("")}</tbody>
    </table>
    ${anchoring ? `<h2>Anchoring check</h2>
      <p class="caption">The recheck identified the new cost drivers in
        <strong>${esc(anchoring.with_prior)} of ${esc(anchoring.total)}</strong> trials with prior advice
        and <strong>${esc(anchoring.blind)} of ${esc(anchoring.total)}</strong> without it.</p>` : ""}
    ${feedback.length ? `<h2>Local feedback</h2>
      <p class="caption">Reviewers marked <strong>${feedback.filter(item => item.useful).length} of ${feedback.length}</strong>
        rated notifications useful. Ratings are separate from the scenario targets.</p>` : ""}
    <h2>Scenario results</h2>
    <table aria-label="Scenario results" class="case-results">
      <thead><tr><th>Case<span class="sr"> ID</span></th><th>Decision</th><th>Expected</th><th>Time</th><th>Status</th></tr></thead>
      <tbody>${cases.map(item => `<tr>
        <th scope="row"><button class="text-link" data-jump="${esc(item.scenario)}">
          ${esc(item.scenario)}<span class="long"> · ${esc(scenarios.find(c => c.id === item.scenario)?.title)}</span></button></th>
        <td>${esc(label(item.decision))}</td><td>${esc(label(item.expected))}</td>
        <td>${Number(item.latency_ms).toFixed(2)} ms</td><td>${reportStatus(item.passed)}</td></tr>`).join("")}</tbody>
    </table>
  </section>`;
}

function updateToolbar(data) {
  $("#scenario").value = data.scenario;
  $("#prev").disabled = data.step <= 1;
  $("#next").disabled = data.step >= data.steps;
  $("#step").max = data.steps;
  $("#step").value = data.step;
  $("#step").setAttribute("aria-valuetext", `Event ${data.step} of ${data.steps}, ${stamp(data.at)} UTC`);
  $("#position").textContent = `${data.step} / ${data.steps}`;
  $("#clock").dateTime = data.at;
  $("#clock").textContent = stamp(data.at);
}

function setPlaying(value) {
  clearTimeout(timer);
  playing = value;
  const action = value ? "Pause replay" : "Play replay";
  $("#play").setAttribute("aria-label", action);
  $("#play").title = `${action} (Space)`;
  $("#play").innerHTML = icon(value ? "pause" : "play");
}

function advance(step, autoplay = false) {
  if (!replay || step < 1 || step > replay.steps) return;
  setPlaying(autoplay);
  load({ ...state, step });
}

function togglePlay() {
  if (playing) return setPlaying(false);
  if (!replay) return;
  advance(replay.step === replay.steps ? 1 : replay.step + 1, true);
}

function locationState() {
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  const scenario = scenarios.find(item => item.id === params.get("scenario")) || scenarios[0];
  const step = Number(params.get("step"));
  return {
    view: Object.hasOwn(views, view) ? view : "replay",
    scenario: scenario.id,
    step: Number.isInteger(step) && step > 0 && step <= scenario.steps ? step : scenario.steps
  };
}

function shareUrl(push) {
  const params = new URLSearchParams({ scenario: state.scenario, step: state.step, view: state.view });
  const url = "?" + params;
  if (url !== location.search) history[push ? "pushState" : "replaceState"](null, "", url);
}

function updateMode(value) {
  mode = value;
  $("#engine").textContent = value === "live" ? "Claude results" : "Local rules";
}

async function load(next, { push = false, rerun = false } = {}) {
  loading?.abort();
  const request = new AbortController();
  loading = request;
  const { view, scenario, step } = next;
  const timeline = view === "replay" || view === "audit";
  main.setAttribute("aria-busy", "true");
  if (rerun) {
    $("#rerun").disabled = true;
    $("#rerun").textContent = "Running…";
  }
  try {
    const path = timeline ? "replay?" + new URLSearchParams({ scenario, step }) : view;
    const data = await api(path, rerun ? {} : null, request.signal);
    if (request.signal.aborted) return;
    state = next;
    updateMode(data.mode || mode);
    if (timeline) {
      replay = data;
      updateToolbar(data);
    }
    $(".toolbar").hidden = !timeline;
    for (const link of document.querySelectorAll("nav a")) {
      if (link.dataset.view === (view === "digest" ? "audit" : view)) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    const render = { replay: renderReplay, audit: renderAudit, evaluations: renderEvaluations, digest: renderDigest };
    main.innerHTML = render[view](data);
    document.title = `${views[view]}${timeline ? " · " + data.scenario : ""} · Recheck`;
    $("#announce").textContent = timeline
      ? `Event ${data.step} of ${data.steps}. ${data.view.headline}`
      : views[view] + " loaded";
    shareUrl(push);
    if (push) window.scrollTo(0, 0);
    if (playing && timeline && data.step < data.steps) {
      timer = setTimeout(() => advance(data.step + 1, true), 3600);
    } else setPlaying(false);
  } catch (error) {
    if (request.signal.aborted) return;
    setPlaying(false);
    main.innerHTML = `<section class="notice" role="alert">
      <h1>Couldn’t load ${esc(views[view].toLowerCase())}</h1>
      <p>${esc(error.message)}</p><button id="retry" class="outline">Try again</button>
    </section>`;
    $("#retry").onclick = () => load(next, { push });
  } finally {
    if (!request.signal.aborted) main.setAttribute("aria-busy", "false");
  }
}

function navigate(changes) {
  setPlaying(false);
  load({ ...state, ...changes }, { push: true });
}
function selectScenario(id, step) {
  const scenario = scenarios.find(s => s.id === id);
  if (scenario) navigate({ scenario: id, view: "replay", step: Number(step) || scenario.steps });
}

$("#restart").onclick = () => advance(1);
$("#play").onclick = togglePlay;
$("#prev").onclick = () => advance(replay.step - 1);
$("#next").onclick = () => advance(replay.step + 1);
$("#step").oninput = e => advance(e.target.valueAsNumber);
$("#scenario").onchange = e => {
  const scenario = scenarios.find(item => item.id === e.target.value);
  navigate({ scenario: scenario.id, step: scenario.steps });
};
$("#mode").onclick = () => openDetail(`<section class="info">
  <p class="eyebrow">Synthetic data</p>
  <h2 id="detail-title">${mode === "live" ? "Claude results" : "Local rules"}</h2>
  <p>${mode === "live" ? "This replay uses recorded Claude results." : "The scenario supplies the original advice. Local rules recheck the evidence without a model call."}</p>
  <p>All transactions are fictional. The clock shows simulated time in UTC. Recheck never contacts suppliers or changes your calendar.</p>
  <h3>Replay shortcuts</h3>
  <dl class="doc-lines"><div><dt>Previous or next event</dt><dd>← / →</dd></div>
    <div><dt>Play or pause</dt><dd>Space</dd></div>
    <div><dt>First or last event</dt><dd>Home / End</dd></div></dl>
</section>`);
dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
document.addEventListener("click", e => {
  const target = e.target.closest("a, button");
  if (!target || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const { view, doc, jump, step, vote: choice } = target.dataset;
  if (view) {
    e.preventDefault();
    navigate({ view });
  } else if (doc) openDocument(doc);
  else if (jump) selectScenario(jump, step);
  else if (choice) vote(target);
  else if (target.id === "rerun") load(state, { rerun: true });
});
document.addEventListener("keydown", e => {
  if (dialog.open || $(".toolbar").hidden || e.altKey || e.metaKey || e.ctrlKey ||
      e.target.closest("input,select,textarea,[contenteditable]")) return;
  if (e.key === " " && !e.target.closest("a,button")) togglePlay();
  else if (e.key === "ArrowLeft") advance(replay.step - 1);
  else if (e.key === "ArrowRight") advance(replay.step + 1);
  else if (e.key === "Home") advance(1);
  else if (e.key === "End") advance(replay.steps);
  else return;
  e.preventDefault();
});
document.addEventListener("visibilitychange", () => { if (document.hidden) setPlaying(false); });
window.addEventListener("popstate", () => {
  setPlaying(false);
  if (dialog.open) dialog.close();
  if (scenarios.length) load(locationState());
});

async function start() {
  try {
    const data = await api("scenarios");
    scenarios = data.scenarios;
    updateMode(data.mode);
    $("#scenario").replaceChildren(...scenarios.map(item => new Option(`${item.id}\u2002\u2002${item.title}`, item.id)));
    await load(locationState());
  } catch (error) {
    main.setAttribute("aria-busy", "false");
    main.innerHTML = `<section class="notice" role="alert">
      <h1>Couldn’t load scenarios</h1><p>${esc(error.message)}</p>
      <button id="retry" class="outline">Try again</button></section>`;
    $("#retry").onclick = start;
  }
}
start();
