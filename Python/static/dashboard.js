const $ = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="csrf-token"]').content;
const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]));
let lastEventId = null;
let refreshRunning = false;

async function api(url, options) {
  const headers = new Headers(options?.headers || {});
  headers.set("X-CSRF-Token", csrf);
  const response = await fetch(url, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) {
    window.location.assign("/login");
    throw new Error("Please sign in again.");
  }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function renderLatest(event) {
  const panel = $("latest-event");
  if (!event) {
    panel.className = "res idle";
    panel.innerHTML = '<div class="hd">SYSTEM STATUS</div><div class="nm">Waiting for a visitor</div><div class="kv">Detection responds as soon as the camera sees a face.</div>';
    return;
  }
  const allowed = event.status === "authorized";
  panel.className = `res ${allowed ? "ok" : "bad"}`;
  panel.innerHTML = `<div class="hd">${allowed ? "ACCESS GRANTED" : "ACCESS DENIED"}</div>
    <div class="body"><div class="face">${allowed ? "✓" : "!"}</div>
    <div><div class="nm">${esc(event.visitor || "Unknown visitor")}</div>
    <div class="kv">Decision: <b>${esc(event.status)}</b><br>Match score: <b>${event.confidence == null ? "—" : (Number(event.confidence) * 100).toFixed(1) + "%"}</b><br>${esc(event.ts)}</div></div></div>`;
}

async function loadStatus() {
  const status = await api("/api/status");
  $("camera-state").textContent = status.camera_online ? "Camera online" : "Camera offline";
  $("camera-dot").className = `dot ${status.camera_online ? "ok" : "warn"}`;
  $("authorized-count").textContent = status.today.authorized;
  $("denied-count").textContent = status.today.unrecognized + status.today.revoked;
  $("alert-count").textContent = status.open_alerts;
  renderLatest(status.last_event);
  if (status.last_event && status.last_event.id !== lastEventId) {
    lastEventId = status.last_event.id;
  }
}

async function loadPeople() {
  const people = await api("/api/visitors");
  $("people-count").textContent = people.length;
  $("people").innerHTML = people.length ? people.map(person => `
    <tr>
      <td><b>${esc(person.name)}</b></td>
      <td><span class="badge ${person.authorized ? "b-ok" : "b-warn"}">${person.authorized ? "Authorized" : "Revoked"}</span></td>
      <td>${esc(person.enrolled_at)}</td>
      <td>
        <button class="btn ghost sm" data-access="${esc(person.name)}" data-authorized="${person.authorized ? "false" : "true"}">
          ${person.authorized ? "Revoke" : "Grant"}
        </button>
        <button class="btn red sm" data-delete="${esc(person.name)}">Delete</button>
      </td>
    </tr>`).join("") : '<tr><td colspan="4" class="muted">No enrolled people.</td></tr>';
}

async function loadEvents() {
  const events = await api("/api/events?limit=12");
  $("events").innerHTML = events.length ? events.map(event => `
    <tr>
      <td>${esc(event.ts)}</td>
      <td>${esc(event.visitor || "Unknown")}</td>
      <td><span class="badge ${event.status === "authorized" ? "b-ok" : "b-bad"}">${esc(event.status)}</span></td>
      <td>${event.confidence == null ? "—" : (Number(event.confidence) * 100).toFixed(1) + "%"}</td>
    </tr>`).join("") : '<tr><td colspan="4" class="muted">No visits recorded.</td></tr>';
}

async function loadAlerts() {
  const alerts = await api("/api/alerts?open=1");
  $("alert-badge").textContent = `${alerts.length} open`;
  $("alerts").innerHTML = alerts.length ? alerts.map(alert => `
    <div class="al" data-alert="${Number(alert.id)}">
      <span class="ai">${alert.level === "critical" ? "!" : "⚑"}</span>
      <div class="m"><b>${esc(alert.message)}</b><small>${esc(alert.ts)}</small></div>
      <button class="btn ghost sm" data-ack="${Number(alert.id)}">Acknowledge</button>
    </div>`).join("") : '<div class="empty">No open alerts.</div>';
}

async function loadEnrollment() {
  const enrollment = await api("/api/enrollment");
  const running = enrollment.status === "queued" || enrollment.status === "running";
  $("enroll-button").disabled = running;
  if (running) {
    $("enrollment-state").textContent = enrollment.status === "queued"
      ? "Enrollment is queued; waiting for the camera."
      : `${enrollment.message} Follow the prompts in the camera window.`;
  } else if (enrollment.status === "completed" || enrollment.status === "failed") {
    $("enrollment-state").textContent = enrollment.message;
  }
}

async function refresh() {
  if (refreshRunning) return;
  refreshRunning = true;
  try {
    await Promise.all([loadStatus(), loadPeople(), loadEvents(), loadAlerts(), loadEnrollment()]);
  } catch (error) {
    $("enrollment-state").textContent = error.message;
  } finally {
    refreshRunning = false;
  }
}

$("enroll-form").addEventListener("submit", async event => {
  event.preventDefault();
  $("enroll-button").disabled = true;
  try {
    const result = await api("/api/enrollment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: $("person-name").value.trim() }),
    });
    $("enrollment-state").textContent = result.status === "queued"
      ? "Enrollment queued. The guided camera capture will start shortly."
      : "Enrollment request accepted.";
    await refresh();
  } catch (error) {
    $("enrollment-state").textContent = error.message;
    $("enroll-button").disabled = false;
  }
});

$("people").addEventListener("click", async event => {
  const accessButton = event.target.closest("[data-access]");
  const deleteButton = event.target.closest("[data-delete]");
  try {
    if (accessButton) {
      await api(`/api/visitors/${encodeURIComponent(accessButton.dataset.access)}/access`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ authorized: accessButton.dataset.authorized === "true" }),
      });
      await loadPeople();
    } else if (deleteButton) {
      const name = deleteButton.dataset.delete;
      if (!window.confirm(`Permanently delete ${name} and their enrolled face data?`)) return;
      deleteButton.disabled = true;
      await api(`/api/visitors/${encodeURIComponent(name)}`, { method: "DELETE" });
      await refresh();
    }
  } catch (error) {
    window.alert(error.message);
    if (deleteButton) deleteButton.disabled = false;
  }
});

$("alerts").addEventListener("click", async event => {
  const button = event.target.closest("[data-ack]");
  if (!button) return;
  try {
    await api(`/api/alerts/${button.dataset.ack}/ack`, { method: "POST" });
    await loadAlerts();
  } catch (error) {
    window.alert(error.message);
  }
});

function refreshFrame() {
  $("live-frame").src = `/live.jpg?t=${Date.now()}`;
}

refresh();
refreshFrame();
setInterval(refresh, 2000);
setInterval(refreshFrame, 400);
