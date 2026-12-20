// Conditionally load Popover API polyfill only if native support is absent
if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
  import("https://unpkg.com/@oddbird/popover-polyfill@latest/dist/popover.min.js").catch(() => {});
}

const state = {
  user: null,
  dashboard: null,
  credentials: [],
  activeView: "approval",
  pipelineMode: "table",
  activeJobId: null,
  activeBookmarklet: "",
  searchQuery: "",
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const VIEW_META = {
  approval: {
    title: "Approval Queue",
    subtitle: "Review pre-filled applications, tailored LaTeX resumes, and screenshots before giving your final Yes.",
  },
  pipeline: {
    title: "Pipeline & Tracker",
    subtitle: "Track every application across Discovered, Pending Approval, Submitted, Interviewing, and Offer.",
  },
  discover: {
    title: "Job Discovery",
    subtitle: "Search Remotive, Himalayas, Hiring.cafe, RemoteOK, Arbeitnow, Jobicy, The Muse, HN Jobs, WeWorkRemotely & ATS boards.",
  },
  sources: {
    title: "Platforms & Health Monitor",
    subtitle: "Full directory of connected job websites with live uptime, latency, jobs-pulled counters, and diagnostic telemetry.",
  },
  latex: {
    title: "LaTeX Studio",
    subtitle: "Master .tex resume editor, live ATS parser, and instant print/PDF preview.",
  },
  autopilot: {
    title: "Auto-Pilot & Logs",
    subtitle: "Configure autonomous background discovery, form pre-filling, email alerts, and view run history.",
  },
  connections: {
    title: "Credentials & Setup",
    subtitle: "Encrypted portal credentials, persistent browser session, AI provider, job boards, and applicant profile.",
  },
};

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    if (res.status === 401 && !url.startsWith("/api/auth/")) {
      showAuthScreen();
    }
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function announce(message) {
  if (typeof document.ariaNotify === "function") {
    document.ariaNotify(message);
    return;
  }
  const region = $("#live-announcer");
  if (region) {
    region.textContent = "";
    requestAnimationFrame(() => { region.textContent = message; });
  }
}

let toastCounter = 0;
function showToast(message, kind = "info") {
  const region = $("#toast-region");
  if (!region) return;
  const id = `toast-${++toastCounter}`;
  const toast = document.createElement("div");
  toast.id = id;
  toast.className = `toast-item toast-${kind}`;
  toast.setAttribute("popover", "manual");
  toast.innerHTML = `
    <span>${escapeHtml(message)}</span>
    <button type="button" class="btn btn-secondary btn-sm" popovertarget="${id}" popovertargetaction="hide" aria-label="Close notification">Dismiss</button>
  `;
  region.appendChild(toast);
  toast.showPopover?.();
  announce(message);

  let timer = setTimeout(() => {
    if (!toast.matches(":focus-within")) {
      try { toast.hidePopover?.(); } catch {}
      toast.remove();
    }
  }, 5500);

  toast.addEventListener("focusout", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      try { toast.hidePopover?.(); } catch {}
      toast.remove();
    }, 3000);
  });
  toast.addEventListener("toggle", (e) => {
    if (e.newState === "closed") {
      clearTimeout(timer);
      toast.remove();
    }
  });
}

/* ---------- Navigation & Mobile Drawer ---------- */
const mobileDrawer = $("#mobile-drawer");
const desktopNav = $(".sidebar-nav");
const mobileNavClone = $("#mobile-nav-clone");
if (desktopNav && mobileNavClone) {
  mobileNavClone.innerHTML = desktopNav.innerHTML;
}

const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function ensureTabGlider(tablist) {
  if (!tablist) return null;
  let glider = tablist.querySelector(":scope > .tab-glider");
  if (!glider) {
    glider = document.createElement("span");
    glider.className = "tab-glider";
    glider.setAttribute("aria-hidden", "true");
    tablist.appendChild(glider);
    tablist.classList.add("has-glider");
    if (typeof ResizeObserver === "function") {
      const ro = new ResizeObserver(() => {
        const active = tablist.querySelector('[role="tab"][aria-selected="true"]');
        if (active) syncTabGlider(tablist, active, false);
      });
      ro.observe(tablist);
    }
  }
  return glider;
}

function syncTabGlider(tablist, btn, animate = true) {
  if (!tablist || !btn) return;
  const glider = ensureTabGlider(tablist);
  if (!glider) return;
  const width = btn.offsetWidth;
  if (width <= 0) return;

  const left = btn.offsetLeft;
  const top = btn.offsetTop + btn.offsetHeight - 2;
  const prevTop = Number(glider.dataset.rowTop ?? top);
  const crossedRow = Math.abs(prevTop - top) >= 8;
  glider.dataset.rowTop = String(top);

  if (!animate || crossedRow || prefersReducedMotion()) {
    glider.classList.remove("is-ready");
  }
  glider.style.opacity = "1";
  glider.style.transform = `translate3d(${left}px, ${top}px, 0) scaleX(${width})`;
  if (!animate || crossedRow) {
    void glider.offsetWidth;
    glider.classList.add("is-ready");
  } else if (!glider.classList.contains("is-ready")) {
    requestAnimationFrame(() => glider.classList.add("is-ready"));
  }
}

function flashCopiedButton(btn, originalLabel) {
  if (!btn) return;
  const label = originalLabel || btn.dataset.origLabel || btn.textContent;
  btn.dataset.origLabel = label;
  clearTimeout(Number(btn.dataset.copyTimer || 0));
  btn.textContent = "✓ Copied";
  btn.classList.add("btn-copied");
  if (typeof btn.animate === "function") {
    const kfs = prefersReducedMotion()
      ? [{ opacity: 0.5 }, { opacity: 1 }]
      : [{ opacity: 0.65, transform: "scale(0.95)" }, { opacity: 1, transform: "scale(1)" }];
    btn.animate(kfs, { duration: 180, easing: "cubic-bezier(0.23, 1, 0.32, 1)" });
  }
  btn.dataset.copyTimer = String(
    setTimeout(() => {
      btn.textContent = label;
      btn.classList.remove("btn-copied");
    }, 1800)
  );
}

async function animateCardExit(cardEl) {
  if (!cardEl || typeof cardEl.animate !== "function") return;
  const kfs = prefersReducedMotion()
    ? [{ opacity: 1 }, { opacity: 0 }]
    : [{ opacity: 1, transform: "scale(1)" }, { opacity: 0, transform: "scale(0.96)" }];
  const anim = cardEl.animate(kfs, {
    duration: prefersReducedMotion() ? 140 : 180,
    easing: "cubic-bezier(0.23, 1, 0.32, 1)",
    fill: "forwards",
  });
  try {
    await anim.finished;
  } catch {}
}

function switchView(viewName) {
  state.activeView = viewName;
  for (const sec of $$(".view-section")) {
    sec.hidden = sec.id !== `view-${viewName}`;
  }
  for (const btn of $$(".nav-item")) {
    if (btn.dataset.view === viewName) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  }
  const meta = VIEW_META[viewName] || VIEW_META.approval;
  $("#main-heading").textContent = meta.title;
  $("#main-subtitle").textContent = meta.subtitle;
  if (mobileDrawer?.open) mobileDrawer.close();
  if (viewName === "connections") {
    const activeSettingsTab = $('.settings-tabs [role="tab"][aria-selected="true"]');
    if (activeSettingsTab) requestAnimationFrame(() => syncTabGlider($(".settings-tabs"), activeSettingsTab, false));
  }
}

document.addEventListener("click", (e) => {
  const navBtn = e.target.closest(".nav-item[data-view]");
  if (navBtn) switchView(navBtn.dataset.view);
});

$("#btn-open-drawer")?.addEventListener("click", () => {
  mobileDrawer.showModal();
  $("#btn-open-drawer").setAttribute("aria-expanded", "true");
});
$("#btn-close-drawer")?.addEventListener("click", () => mobileDrawer.close());
mobileDrawer?.addEventListener("close", () => {
  $("#btn-open-drawer")?.setAttribute("aria-expanded", "false");
});

/* ---------- Dialog Light-Dismiss Fallback & ReturnValue Reset ---------- */
for (const dlg of $$("dialog")) {
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    dlg.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
    dlg.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e)) dlg.close();
    });
  }
  dlg.addEventListener("close", () => { dlg.returnValue = ""; });
}

/* ---------- Mini Tabs inside Review Dialog ---------- */
const rTabs = $$('.mini-tabs [role="tab"]');
const rPanels = $$('#review-dialog [role="tabpanel"]');

function activateReviewTab(btn, focus = false) {
  const target = btn.dataset.rpanel;
  for (const t of rTabs) {
    const sel = t === btn;
    t.setAttribute("aria-selected", String(sel));
    t.tabIndex = sel ? 0 : -1;
  }
  for (const p of rPanels) {
    const show = p.id === target;
    if (show) {
      p.removeAttribute("hidden");
      p.tabIndex = 0;
    } else {
      p.setAttribute("hidden", "until-found");
      p.removeAttribute("tabindex");
    }
  }
  syncTabGlider($(".mini-tabs"), btn, true);
  if (focus) btn.focus();
}

for (const btn of rTabs) {
  btn.addEventListener("click", () => activateReviewTab(btn));
  btn.addEventListener("keydown", (e) => {
    const idx = rTabs.indexOf(btn);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      activateReviewTab(rTabs[(idx + 1) % rTabs.length], true);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      activateReviewTab(rTabs[(idx - 1 + rTabs.length) % rTabs.length], true);
    }
  });
}

/* ---------- Sortable Table (per sortable-table guide) ---------- */
const pipelineTable = $("#pipeline-table");
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

function sortPipelineTable(button) {
  const th = button.closest("th");
  const tbody = pipelineTable.tBodies[0];
  const dir = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
  for (const header of pipelineTable.tHead.rows[0].cells) header.removeAttribute("aria-sort");
  th.setAttribute("aria-sort", dir);

  const colIdx = th.cellIndex;
  const colType = th.dataset.type || "text";
  const factor = dir === "ascending" ? 1 : -1;

  const val = (row) => row.cells[colIdx].dataset.value ?? row.cells[colIdx].textContent.trim();
  const rows = [...tbody.rows].sort((a, b) =>
    factor * (colType === "number" ? Number(val(a)) - Number(val(b)) : collator.compare(val(a), val(b)))
  );

  const applyMove = () => {
    for (const row of rows) {
      if (typeof tbody.moveBefore === "function") tbody.moveBefore(row, null);
      else tbody.appendChild(row);
    }
  };
  if (typeof pipelineTable.startViewTransition === "function") {
    pipelineTable.startViewTransition(applyMove);
  } else {
    applyMove();
  }
  $("#sort-status").textContent = `Sorted by ${button.textContent.trim()}, ${dir}, ${rows.length} rows`;
}

if (pipelineTable) {
  pipelineTable.addEventListener("command", (e) => {
    if (e.command === "--sort") sortPipelineTable(e.source);
  });
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    for (const btn of pipelineTable.tHead.querySelectorAll('button[command="--sort"]')) {
      btn.addEventListener("click", () => sortPipelineTable(btn));
    }
  }
}

/* ---------- Theme Toggle ---------- */
const systemDarkQuery = window.matchMedia("(prefers-color-scheme: dark)");

function suppressThemeTransitions(applyTheme) {
  const style = document.createElement("style");
  style.append(document.createTextNode("*,*::before,*::after{transition:none !important}"));
  document.head.append(style);
  try {
    applyTheme();
  } finally {
    if (document.body) void document.body.offsetHeight;
    requestAnimationFrame(() => {
      requestAnimationFrame(() => style.remove());
    });
  }
}

function syncThemeUI() {
  let stored = null;
  try { stored = localStorage.getItem("color-scheme"); } catch {}
  const active = stored === "light" || stored === "dark" ? stored : "system";
  const resolved = active === "system" ? (systemDarkQuery.matches ? "dark" : "light") : active;
  document.documentElement.dataset.theme = resolved;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.content = active === "system" ? "light dark" : active;

  const sysLabel = $("#theme-system-label");
  if (sysLabel) sysLabel.textContent = `System (Currently ${systemDarkQuery.matches ? "dark" : "light"})`;
  for (const r of $$('input[name="theme_choice"]')) r.checked = r.value === active;
}

for (const r of $$('input[name="theme_choice"]')) {
  r.addEventListener("change", () => {
    try {
      if (r.value === "system") localStorage.removeItem("color-scheme");
      else localStorage.setItem("color-scheme", r.value);
    } catch {}
    suppressThemeTransitions(syncThemeUI);
  });
}
systemDarkQuery.addEventListener("change", () => suppressThemeTransitions(syncThemeUI));
window.addEventListener("storage", (e) => {
  if (e.key === "color-scheme") suppressThemeTransitions(syncThemeUI);
});

/* ---------- Settings Sub-Tabs (per tabs guide) ---------- */
const sTabs = $$('.settings-tabs [role="tab"]');
const sPanels = $$('#view-connections [role="tabpanel"]');

function activateSettingsTab(btn, focus = false) {
  if (!btn) return;
  const target = btn.dataset.spanel;
  for (const t of sTabs) {
    const sel = t === btn;
    t.setAttribute("aria-selected", String(sel));
    t.tabIndex = sel ? 0 : -1;
  }
  for (const p of sPanels) {
    const show = p.id === target;
    if (show) {
      p.removeAttribute("hidden");
      p.tabIndex = 0;
    } else {
      p.setAttribute("hidden", "until-found");
      p.removeAttribute("tabindex");
    }
  }
  syncTabGlider($(".settings-tabs"), btn, true);
  btn.scrollIntoView({ block: "nearest", inline: "nearest" });
  if (focus) btn.focus();
}

for (const btn of sTabs) {
  btn.addEventListener("click", () => activateSettingsTab(btn));
  btn.addEventListener("keydown", (e) => {
    const idx = sTabs.indexOf(btn);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      activateSettingsTab(sTabs[(idx + 1) % sTabs.length], true);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      activateSettingsTab(sTabs[(idx - 1 + sTabs.length) % sTabs.length], true);
    } else if (e.key === "Home") {
      e.preventDefault();
      activateSettingsTab(sTabs[0], true);
    } else if (e.key === "End") {
      e.preventDefault();
      activateSettingsTab(sTabs[sTabs.length - 1], true);
    }
  });
}

for (const panel of sPanels) {
  panel.addEventListener("beforematch", () => {
    const owner = sTabs.find((t) => t.dataset.spanel === panel.id);
    if (owner) activateSettingsTab(owner);
  });
}

function syncConditionalSettingsUI() {
  const autoSub = $("#ap-auto-submit")?.checked;
  const threshInput = $("#ap-auto-thresh");
  const threshField = $("#ap-thresh-field");
  if (threshInput && threshField) {
    threshInput.disabled = !autoSub;
    threshField.classList.toggle("is-dimmed", !autoSub);
  }

  const smtpOn = $("#smtp-enabled")?.checked;
  const smtpGroup = $("#smtp-fields-group");
  if (smtpGroup) {
    smtpGroup.classList.toggle("is-dimmed", !smtpOn);
    for (const el of smtpGroup.querySelectorAll("input, button")) {
      el.disabled = !smtpOn;
    }
  }

  const customCompiler = $("#conn-latex")?.value === "custom";
  const pathInput = $("#conn-latex-path");
  const pathField = $("#conn-latex-path-field");
  if (pathInput && pathField) {
    pathInput.disabled = !customCompiler;
    pathField.classList.toggle("is-dimmed", !customCompiler);
  }
}

$("#ap-auto-submit")?.addEventListener("change", syncConditionalSettingsUI);
$("#smtp-enabled")?.addEventListener("change", syncConditionalSettingsUI);
$("#conn-latex")?.addEventListener("change", syncConditionalSettingsUI);

/* ---------- Keyboard Shortcuts (/ to search, Ctrl/Cmd+K for commands) ---------- */
document.addEventListener("keydown", (e) => {
  const tag = document.activeElement?.tagName?.toLowerCase();
  const typing = tag === "input" || tag === "textarea" || tag === "select";
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    $("#cmd-dialog").showModal();
  } else if (e.key === "/" && !typing) {
    e.preventDefault();
    $("#global-filter").focus();
  }
});

/* ---------- Rendering ---------- */
function formatStatus(status) {
  const map = {
    discovered: "Discovered",
    filled_pending_approval: "Pending Approval",
    approved: "Approved (Handoff)",
    submitted: "Submitted",
    interviewing: "Interviewing",
    offer: "Offer",
    needs_user_action: "Needs Action",
    rejected: "Skipped",
  };
  return map[status] || status;
}

function matchesGlobalFilter(job) {
  const q = state.searchQuery.trim().toLowerCase();
  if (!q) return true;
  const blob = `${job.title} ${job.company} ${job.location} ${job.source} ${(job.matched_skills || []).join(" ")}`.toLowerCase();
  return blob.includes(q);
}

function renderDashboard(data) {
  state.dashboard = data;
  const { counts, capabilities, connections, resume, profile, jobs, autopilot } = data;

  if (data.user) {
    state.user = data.user;
    $("#user-display-name").textContent = data.user.full_name || "Candidate";
    $("#user-display-email").textContent = data.user.email || "";
  }
  $("#kpi-pending").textContent = counts.pending_approval + counts.needs_user_action;
  $("#kpi-discovered").textContent = counts.discovered;
  $("#kpi-submitted").textContent = counts.submitted;
  $("#kpi-interviews").textContent = counts.interviewing + counts.offer;

  for (const el of $$("#nav-badge-approval")) el.textContent = counts.pending_approval + counts.needs_user_action;
  for (const el of $$("#nav-badge-total")) el.textContent = counts.total;
  const srcSum = data.sources?.summary || {};
  for (const el of $$("#nav-badge-sources")) el.textContent = `${srcSum.healthy || 0}/${srcSum.total || 0}`;

  // Sidebar readiness
  $("#foot-vault").textContent = `Vault: ${capabilities.credentials_count} saved`;
  $("#dot-vault").className = "dot ok";

  $("#foot-llm").textContent = connections.llm_provider === "none" ? "AI: Rule-based" : `AI: ${connections.llm_provider}`;
  $("#dot-llm").className = `dot ${connections.llm_provider === "none" ? "warn" : "ok"}`;

  $("#foot-pw").textContent = capabilities.playwright?.installed ? "Browser: Playwright Ready" : "Browser: Bookmarklet/Manual";
  $("#dot-pw").className = `dot ${capabilities.playwright?.installed ? "ok" : "warn"}`;

  $("#foot-tex").textContent = capabilities.latex_compiler ? "LaTeX: Compiler Ready" : "LaTeX: Print-to-PDF";
  window.__latexCompilerReady = Boolean(capabilities.latex_compiler);
  const openPdfBtn = $("#btn-open-pdf");
  if (openPdfBtn) openPdfBtn.hidden = !window.__latexCompilerReady;
  const printViewBtn = $("#btn-print-view");
  if (printViewBtn && window.__latexCompilerReady) {
    printViewBtn.href = "/api/resume/pdf";
  }
  $("#dot-tex").className = `dot ${capabilities.latex_compiler ? "ok" : "warn"}`;

  $("#vault-backend-name").textContent = capabilities.vault_backend || "Local storage";
  const aiBanner = $("#ai-connect-banner");
  if (aiBanner) aiBanner.hidden = connections.llm_provider !== "none";

  // Auto-Pilot status pill
  const apDot = $("#autopilot-dot");
  const apText = $("#autopilot-pill-text");
  if (autopilot?.running) {
    apDot.className = "pulse-dot active running";
    apText.textContent = "Auto-Pilot Running…";
  } else if (connections.autopilot_enabled) {
    apDot.className = "pulse-dot active";
    apText.textContent = "Auto-Pilot Active";
  } else {
    apDot.className = "pulse-dot";
    apText.textContent = "Run Auto-Pilot";
  }

  renderApprovalQueue(jobs);
  renderPipeline(jobs);
  renderDiscoverTable(jobs);
  renderResumeStudio(resume);
  renderAutopilotPanel(autopilot, connections);
  renderSourcesView(data.sources);
  renderProfileForm(profile);
  renderConnectionsForm(connections);
  syncConditionalSettingsUI();
}

function renderApprovalQueue(jobs) {
  const filter = $("#approval-filter").value;
  const prepared = jobs.filter((j) => j.status !== "discovered" && matchesGlobalFilter(j));
  const filtered = prepared.filter((j) => {
    if (filter === "actionable") return j.status === "filled_pending_approval" || j.status === "needs_user_action";
    if (filter === "approved") return j.status === "approved";
    if (filter === "submitted") return j.status === "submitted";
    if (filter === "rejected") return j.status === "rejected";
    return true;
  });

  const container = $("#approval-cards");
  const empty = $("#approval-empty");
  container.innerHTML = "";
  if (filtered.length === 0) {
    empty.hidden = false;
    return;
  }
  empty.hidden = true;

  for (const job of filtered) {
    const card = document.createElement("article");
    card.className = "approval-card";
    const matched = (job.matched_skills || []).slice(0, 5).map((s) => `<span class="chip good">${escapeHtml(s)}</span>`).join("");
    const missing = (job.missing_skills || []).slice(0, 2).map((s) => `<span class="chip gap">Gap: ${escapeHtml(s)}</span>`).join("");
    const tailorBadge = job.tailor_mode === "ai" ? `<span class="chip good">AI Personalized</span>` : `<span class="chip">Auto-Tailored</span>`;
    const notesPreview = (job.personalization_notes || []).slice(0, 2).map((n) => escapeHtml(n)).join(" • ");
    card.innerHTML = `
      <div class="approval-card-top">
        <div>
          <h3>${escapeHtml(job.title)}</h3>
          <p class="muted small">${escapeHtml(job.company)} &middot; ${escapeHtml(job.location)} &middot; ${escapeHtml(job.ats_type.toUpperCase())}</p>
        </div>
        <div class="inline-actions">
          ${tailorBadge}
          <span class="match-pill">${job.match_score}%</span>
          <span class="status-badge status-${escapeHtml(job.status)}">${escapeHtml(formatStatus(job.status))}</span>
        </div>
      </div>
      <p class="small muted">${notesPreview || escapeHtml(job.match_reason || job.description)}</p>
      <div class="chip-row">${matched}${missing}</div>
      <div class="inline-actions">
        <button type="button" class="btn btn-primary btn-sm" data-action="review" data-job-id="${job.id}">Inspect Filled Form</button>
        ${(job.status === "filled_pending_approval" || job.status === "needs_user_action")
          ? `<button type="button" class="btn btn-success btn-sm" data-action="quick-approve" data-job-id="${job.id}">Yes — Approve</button>
             <button type="button" class="btn btn-danger-outline btn-sm" data-action="quick-reject" data-job-id="${job.id}">Skip</button>`
          : ""}
        <a href="${escapeHtml(job.apply_url)}" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">Open Link</a>
      </div>
    `;
    container.appendChild(card);
  }
}

function renderPipeline(jobs) {
  const stageFilter = $("#stage-filter").value;
  const visible = jobs.filter((j) => matchesGlobalFilter(j) && (stageFilter === "all" || j.pipeline_stage === stageFilter));

  const tbody = $("#pipeline-tbody");
  tbody.innerHTML = "";
  const stageOptions = ["discovered", "filled_pending_approval", "submitted", "interviewing", "offer", "rejected"];

  for (const job of visible) {
    const tr = document.createElement("tr");
    const optsHtml = stageOptions.map((st) => `<option value="${st}" ${job.pipeline_stage === st ? "selected" : ""}>${escapeHtml(formatStatus(st))}</option>`).join("");
    tr.innerHTML = `
      <th scope="row" data-value="${escapeHtml(job.title)} ${escapeHtml(job.company)}">
        <div>${escapeHtml(job.title)}</div>
        <div class="small muted">${escapeHtml(job.company)}</div>
      </th>
      <td data-label="Match" data-value="${job.match_score}" class="tabular"><strong>${job.match_score}%</strong></td>
      <td data-label="Location">${escapeHtml(job.location)}</td>
      <td data-label="ATS / Source">${escapeHtml(job.source)} <span class="small muted">(${escapeHtml(job.ats_type)})</span></td>
      <td data-label="Stage" data-value="${escapeHtml(job.pipeline_stage)}">
        <label class="visually-hidden" for="stage-${job.id}">Pipeline stage for ${escapeHtml(job.title)}</label>
        <select id="stage-${job.id}" data-stage-job="${job.id}">${optsHtml}</select>
      </td>
      <td data-label="Actions">
        <div class="inline-actions">
          ${job.status === "discovered"
            ? `<button type="button" class="btn btn-primary btn-sm" data-action="prepare" data-job-id="${job.id}">Pre-Fill</button>`
            : `<button type="button" class="btn btn-secondary btn-sm" data-action="review" data-job-id="${job.id}">Review</button>`
          }
          <a href="${escapeHtml(job.url)}" target="_blank" rel="noopener" class="btn btn-ghost btn-sm">Link</a>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  }

  // Kanban board
  const kanban = $("#pipeline-kanban");
  kanban.innerHTML = "";
  const cols = [
    { key: "discovered", label: "Discovered" },
    { key: "filled_pending_approval", label: "Awaiting Yes" },
    { key: "submitted", label: "Submitted" },
    { key: "interviewing", label: "Interviewing" },
    { key: "offer", label: "Offer" },
  ];
  for (const col of cols) {
    const colJobs = visible.filter((j) => j.pipeline_stage === col.key || (col.key === "filled_pending_approval" && j.pipeline_stage === "needs_user_action"));
    const colEl = document.createElement("div");
    colEl.className = "kanban-col";
    colEl.innerHTML = `<div class="kanban-col-head"><span>${col.label}</span><span class="nav-badge">${colJobs.length}</span></div>`;
    for (const j of colJobs.slice(0, 20)) {
      const kCard = document.createElement("div");
      kCard.className = "kanban-card";
      kCard.innerHTML = `
        <strong>${escapeHtml(j.title)}</strong>
        <span class="small muted">${escapeHtml(j.company)} &middot; <span class="tabular">${j.match_score}%</span></span>
        <div class="inline-actions">
          ${j.status === "discovered"
            ? `<button type="button" class="btn btn-primary btn-sm" data-action="prepare" data-job-id="${j.id}">Pre-Fill</button>`
            : `<button type="button" class="btn btn-secondary btn-sm" data-action="review" data-job-id="${j.id}">Inspect</button>`
          }
        </div>
      `;
      colEl.appendChild(kCard);
    }
    kanban.appendChild(colEl);
  }
}

function renderDiscoverTable(jobs) {
  const tbody = $("#discover-tbody");
  tbody.innerHTML = "";
  const filtered = jobs.filter(matchesGlobalFilter);
  if (filtered.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No matching jobs yet. Click <strong>Search All Websites</strong> above.</td></tr>`;
    return;
  }
  for (const job of filtered) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <th scope="row">
        <div>${escapeHtml(job.title)}</div>
        <div class="small muted">${escapeHtml(job.company)} &middot; ${escapeHtml(job.location)}</div>
      </th>
      <td data-label="Match" class="tabular"><strong>${job.match_score}%</strong></td>
      <td data-label="Skills Alignment"><div class="chip-row">${(job.matched_skills || []).slice(0, 4).map((s) => `<span class="chip good">${escapeHtml(s)}</span>`).join("")}</div></td>
      <td data-label="Source / ATS">${escapeHtml(job.source)} <span class="small muted">(${escapeHtml(job.ats_type)})</span></td>
      <td data-label="Status"><span class="status-badge status-${escapeHtml(job.status)}">${escapeHtml(formatStatus(job.status))}</span></td>
      <td data-label="Actions">
        <div class="inline-actions">
          ${job.status === "discovered"
            ? `<button type="button" class="btn btn-primary btn-sm" data-action="prepare" data-job-id="${job.id}">Prepare &amp; Fill</button>`
            : `<button type="button" class="btn btn-secondary btn-sm" data-action="review" data-job-id="${job.id}">Review</button>`
          }
          <a href="${escapeHtml(job.url)}" target="_blank" rel="noopener" class="btn btn-ghost btn-sm">Link</a>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  }
}

function renderResumeStudio(resume) {
  if (!resume?.raw_tex) return;
  $("#resume-label").value = resume.label || "";
  $("#resume-tex").value = resume.raw_tex || "";
  const p = resume.parsed || {};
  $("#parsed-resume-box").innerHTML = `
    <p><strong>${escapeHtml(p.full_name || "—")}</strong> &middot; <span class="muted">${escapeHtml(p.email || "—")}</span></p>
    <p class="small muted">${escapeHtml(p.phone || "")} ${escapeHtml(p.linkedin_url || "")} ${escapeHtml(p.github_url || "")}</p>
    <div class="chip-row">${(p.skills || []).map((s) => `<span class="chip">${escapeHtml(s)}</span>`).join("")}</div>
    <p class="small muted" style="margin-block-start:0.6rem">Sections: ${(p.sections || []).map((s) => escapeHtml(s.title)).join(" • ")}</p>
  `;
  const frame = $("#resume-preview-frame");
  if (frame) {
    const targetSrc = window.__latexCompilerReady ? "/api/resume/pdf" : "/api/resume/print";
    if (!frame.dataset.loadedSrc || frame.dataset.loadedSrc !== targetSrc) {
      frame.dataset.loadedSrc = targetSrc;
      frame.src = `${targetSrc}?t=${Date.now()}`;
    }
  }
}

function renderAutopilotPanel(autopilot, connections) {
  $("#ap-enabled").checked = Boolean(connections.autopilot_enabled);
  $("#ap-interval").value = connections.autopilot_interval_minutes ?? 60;
  $("#ap-min-score").value = connections.min_match_score ?? 40;
  $("#ap-max-prep").value = connections.autopilot_max_prepare ?? 5;
  $("#ap-auto-submit").checked = Boolean(connections.autopilot_auto_submit);
  $("#ap-auto-thresh").value = connections.autopilot_auto_submit_threshold ?? 92;

  $("#smtp-enabled").checked = Boolean(connections.smtp_enabled);
  $("#smtp-host").value = connections.smtp_host || "smtp.gmail.com";
  $("#smtp-port").value = connections.smtp_port ?? 587;
  $("#smtp-user").value = connections.smtp_username || "";
  $("#smtp-pass").value = connections.smtp_password || "";
  $("#smtp-to").value = connections.notify_email || "";

  $("#ap-status-note").textContent = autopilot?.next_check_note || "Idle";
  const runsEl = $("#autopilot-runs-list");
  runsEl.innerHTML = "";
  const runs = autopilot?.recent_runs || [];
  if (runs.length === 0) {
    runsEl.innerHTML = `<p class="muted small">No Auto-Pilot runs yet. Click <strong>Run Auto-Pilot</strong> to execute a full search &amp; pre-fill pass.</p>`;
    return;
  }
  for (const r of runs) {
    const item = document.createElement("div");
    item.className = "run-item";
    item.innerHTML = `
      <div>
        <strong>${escapeHtml(r.trigger.toUpperCase())}</strong> &middot; <span class="small muted">${escapeHtml(r.started_at.slice(0, 19).replace("T", " "))}</span>
        <div class="small muted">${escapeHtml(r.summary)}</div>
      </div>
      <span class="status-badge status-${r.status === "completed" ? "submitted" : "rejected"}">${escapeHtml(r.status)}</span>
    `;
    runsEl.appendChild(item);
  }
}

function renderProfileForm(p) {
  if (!p) return;
  $("#prof-name").value = p.full_name || "";
  $("#prof-email").value = p.email || "";
  $("#prof-phone").value = p.phone || "";
  $("#prof-location").value = p.location || "";
  $("#prof-linkedin").value = p.linkedin_url || "";
  $("#prof-github").value = p.github_url || "";
  $("#prof-portfolio").value = p.portfolio_url || "";
  $("#prof-years").value = p.years_experience || "";
  $("#prof-auth").value = p.work_authorization || "";
  $("#prof-sponsor").value = p.requires_sponsorship || "No";
  $("#prof-salary").value = p.salary_expectation || "";
  $("#prof-notice").value = p.notice_period || "";
  $("#prof-roles").value = p.target_roles || "";
  $("#prof-pref-loc").value = p.preferred_locations || "";
  $("#prof-excluded").value = p.excluded_keywords || "";
  $("#prof-remote-only").checked = Boolean(p.remote_only);
  $("#prof-why").value = p.custom_qa?.why_company || "";
}

function renderConnectionsForm(c) {
  if (!c) return;
  $("#conn-provider").value = c.llm_provider || "none";
  $("#conn-model").value = c.llm_model || "";
  $("#conn-key").value = c.llm_api_key || "";
  $("#conn-base").value = c.llm_base_url || "";
  $("#conn-gh").value = (c.greenhouse_boards || []).join(", ");
  $("#conn-lever").value = (c.lever_boards || []).join(", ");
  $("#conn-ashby").value = (c.ashby_boards || []).join(", ");
  $("#conn-sr").value = (c.smartrecruiters_boards || []).join(", ");
  $("#conn-workable").value = (c.workable_boards || []).join(", ");
  $("#conn-feeds").value = (c.custom_feeds || []).join(", ");
  $("#conn-latex").value = c.latex_compiler || "auto";
  $("#conn-latex-path").value = c.latex_custom_path || "";
  $("#conn-browser").value = c.browser_mode || "headless";
  $("#conn-persistent").checked = Boolean(c.use_persistent_browser);
  $("#conn-autoshot").checked = Boolean(c.auto_screenshot);
  const enabled = new Set(c.enabled_sources || []);
  for (const cb of $$("#sources-checkboxes input[type='checkbox']")) cb.checked = enabled.has(cb.value);
}

function renderCredentials(items) {
  const list = $("#credentials-list");
  list.innerHTML = "";
  if (!items || items.length === 0) {
    list.innerHTML = `<p class="muted small">No portal credentials stored yet. Add one above or launch the persistent login browser.</p>`;
    return;
  }
  for (const item of items) {
    const row = document.createElement("div");
    row.className = "cred-item";
    row.innerHTML = `
      <div>
        <strong>${escapeHtml(item.service_name)}</strong> <span class="chip">${escapeHtml(item.category)}</span>
        <div class="small muted">${escapeHtml(item.username || "—")} &middot; ${escapeHtml(item.masked_secret || "(no password)")}</div>
      </div>
      <button type="button" class="btn btn-danger-outline btn-sm" data-del-cred="${item.id}">Remove</button>
    `;
    list.appendChild(row);
  }
}

function renderSourcesView(sourcesData) {
  if (!sourcesData) return;
  const { summary, sources, recent_logs } = sourcesData;
  $("#src-kpi-healthy").textContent = `Healthy: ${summary.healthy || 0}`;
  $("#src-kpi-degraded").textContent = `Degraded: ${summary.degraded || 0}`;
  $("#src-kpi-down").textContent = `Down: ${summary.down || 0}`;
  $("#src-kpi-pulled").textContent = `Jobs Pulled: ${summary.total_jobs_pulled || 0}`;

  const tbody = $("#sources-tbody");
  tbody.innerHTML = "";
  for (const s of sources || []) {
    const tr = document.createElement("tr");
    const stClass = s.last_status === "healthy" ? "submitted" : s.last_status === "degraded" ? "needs_user_action" : s.last_status === "down" ? "rejected" : "discovered";
    const stLabel = s.last_status.charAt(0).toUpperCase() + s.last_status.slice(1);
    tr.innerHTML = `
      <th scope="row">
        <div>${escapeHtml(s.name)}</div>
        <div class="small muted"><a href="${escapeHtml(s.website_url)}" target="_blank" rel="noopener">${escapeHtml(s.website_url)}</a></div>
      </th>
      <td data-label="Category">${escapeHtml(s.category)} <div class="small muted">${escapeHtml(s.adapter)}</div></td>
      <td data-label="Enabled">
        <label class="visually-hidden" for="toggle-${escapeHtml(s.source_key)}">Enable ${escapeHtml(s.name)}</label>
        <input type="checkbox" id="toggle-${escapeHtml(s.source_key)}" data-toggle-source="${escapeHtml(s.source_key)}" ${s.enabled ? "checked" : ""}>
      </td>
      <td data-label="Health Status"><span class="status-badge status-${stClass}">${escapeHtml(stLabel)}</span></td>
      <td data-label="Latency" class="tabular">${s.last_latency_ms ? `${s.last_latency_ms} ms` : "—"}</td>
      <td data-label="Pulled (Last / Total)" class="tabular">${s.last_jobs_found || 0} / ${s.total_jobs_pulled || 0}</td>
      <td data-label="Diagnostics" class="small muted">${escapeHtml(s.last_error || (s.last_checked_at ? `Checked ${s.last_checked_at.slice(0, 19).replace("T", " ")}` : "Not checked yet"))}</td>
      <td data-label="Actions">
        <div class="inline-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-check-source="${escapeHtml(s.source_key)}">Test Now</button>
          <button type="button" class="btn btn-danger-outline btn-sm" data-del-source="${escapeHtml(s.source_key)}">Remove</button>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  }

  const logsEl = $("#source-logs-list");
  logsEl.innerHTML = "";
  for (const log of (recent_logs || []).slice(0, 20)) {
    const row = document.createElement("div");
    row.className = "run-item";
    const stClass = log.status === "healthy" ? "submitted" : log.status === "degraded" ? "needs_user_action" : "rejected";
    row.innerHTML = `
      <div>
        <strong>${escapeHtml(log.source_key)}</strong> &middot;
        <span class="tabular small muted">${log.latency_ms} ms &middot; ${log.jobs_found} jobs</span>
        <div class="small muted">${escapeHtml(log.error_message || "OK")} &middot; ${escapeHtml(log.checked_at.slice(0, 19).replace("T", " "))}</div>
      </div>
      <span class="status-badge status-${stClass}">${escapeHtml(log.status)}</span>
    `;
    logsEl.appendChild(row);
  }
}

async function refreshAll() {
  const [dash, creds] = await Promise.all([api("/api/dashboard"), api("/api/credentials")]);
  state.credentials = creds.items || [];
  renderDashboard(dash);
  renderCredentials(state.credentials);
}

/* ---------- Modal Actions ---------- */
async function openReviewModal(jobId) {
  const data = await api(`/api/applications/${jobId}`);
  state.activeJobId = jobId;
  const { job, application } = data;
  state.activeBookmarklet = application.bookmarklet || "";

  $("#review-dialog-title").textContent = `${job.title} — ${job.company}`;
  $("#review-dialog-subtitle").textContent = `${job.location} • Match ${job.match_score}% • ${formatStatus(job.status)} • Mode: ${application.tailor_mode === "ai" ? "AI Personalized" : "Rule-Based Tailoring"}`;

  const pBox = $("#review-personalization-box");
  const pNotes = application.personalization_notes || [];
  pBox.innerHTML = `
    <strong>What was personalized for ${escapeHtml(job.company)}:</strong>
    <ul>${pNotes.map((n) => `<li>${escapeHtml(n)}</li>`).join("") || "<li>Tailored skills ordering, cover letter, and form answers.</li>"}</ul>
  `;

  const list = $("#review-fields-list");
  list.innerHTML = "";
  for (const field of application.form_fields || []) {
    const item = document.createElement("div");
    item.className = "review-field-item";
    const fid = `rf-${field.name}`;
    const isLong = field.type === "textarea" || (field.value || "").length > 100;
    item.innerHTML = `
      <div class="review-field-head">
        <label for="${escapeHtml(fid)}">${escapeHtml(field.label)} ${field.required ? "*" : ""}</label>
        <span class="chip">${escapeHtml(field.confidence || "auto")}</span>
      </div>
      ${isLong
        ? `<textarea id="${escapeHtml(fid)}" data-field-name="${escapeHtml(field.name)}" rows="3">${escapeHtml(field.value || "")}</textarea>`
        : `<input type="text" id="${escapeHtml(fid)}" data-field-name="${escapeHtml(field.name)}" value="${escapeHtml(field.value || "")}">`
      }
    `;
    list.appendChild(item);
  }

  $("#review-cover-letter").value = application.cover_letter || "";
  $("#review-recruiter-note").value = application.recruiter_note || "";
  $("#review-tailored-tex").value = application.tailored_tex || "";
  $("#review-diff-box").textContent = application.latex_diff || "No changes.";
  $("#review-log-box").textContent = application.submission_log || "No logs yet.";
  $("#bookmarklet-link").href = state.activeBookmarklet;

  const shotWrap = $("#review-screenshot-wrap");
  if (application.screenshot_url) {
    $("#review-screenshot-img").src = `${application.screenshot_url}?t=${Date.now()}`;
    shotWrap.hidden = false;
  } else {
    shotWrap.hidden = true;
  }

  $("#review-download-tex").href = `/api/applications/${jobId}/download-tex`;
  $("#review-print-resume").href = `/api/applications/${jobId}/print-resume`;
  $("#review-open-job").href = job.apply_url;
  const pdfBtn = $("#review-download-pdf");
  if (application.has_pdf) {
    pdfBtn.href = `/api/applications/${jobId}/download-pdf`;
    pdfBtn.hidden = false;
  } else {
    pdfBtn.hidden = true;
  }

  activateReviewTab($("#rtab-tex"));
  $("#review-dialog").showModal();
  requestAnimationFrame(() => syncTabGlider($(".mini-tabs"), $("#rtab-tex"), false));
}

function collectModalEdits() {
  const filled_answers = {};
  for (const el of $$("#review-fields-list [data-field-name]")) filled_answers[el.dataset.fieldName] = el.value;
  return {
    filled_answers,
    cover_letter: $("#review-cover-letter").value,
    recruiter_note: $("#review-recruiter-note").value,
    tailored_tex: $("#review-tailored-tex").value,
  };
}

async function prepareJob(jobId, btn) {
  if (btn) btn.disabled = true;
  try {
    await api(`/api/jobs/${jobId}/prepare`, { method: "POST" });
    showToast("Pre-filled application staged in Approval Queue.");
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function approveJob(jobId, btn, cardEl = null) {
  if (btn) btn.disabled = true;
  try {
    const res = await api(`/api/applications/${jobId}/approve`, { method: "POST" });
    showToast(res.message || "Approved!");
    if ($("#review-dialog").open) $("#review-dialog").close();
    if (cardEl) await animateCardExit(cardEl);
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function triggerAutopilot(btn) {
  if (btn) btn.disabled = true;
  showToast("Auto-Pilot cycle started across connected sites…");
  try {
    const res = await api("/api/autopilot/run", { method: "POST", body: JSON.stringify({}) });
    showToast(res.summary || "Auto-Pilot cycle finished.");
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ---------- Event Listeners ---------- */
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-action]");
  if (btn) {
    const jobId = Number(btn.dataset.jobId);
    const act = btn.dataset.action;
    if (act === "prepare") await prepareJob(jobId, btn);
    else if (act === "review") await openReviewModal(jobId);
    else if (act === "quick-approve") {
      await approveJob(jobId, btn, btn.closest(".approval-card"));
    } else if (act === "quick-reject") {
      btn.disabled = true;
      try {
        await api(`/api/applications/${jobId}/reject`, { method: "POST" });
        await animateCardExit(btn.closest(".approval-card"));
        showToast("Application skipped.");
        await refreshAll();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    }
    return;
  }
  const delBtn = e.target.closest("[data-del-cred]");
  if (delBtn) {
    await api(`/api/credentials/${delBtn.dataset.delCred}`, { method: "DELETE" });
    showToast("Credential deleted.");
    await refreshAll();
  }
});

document.addEventListener("change", async (e) => {
  const sel = e.target.closest("select[data-stage-job]");
  if (!sel) return;
  await api(`/api/jobs/${sel.dataset.stageJob}/stage`, {
    method: "PATCH",
    body: JSON.stringify({ pipeline_stage: sel.value }),
  });
  showToast(`Updated stage to ${formatStatus(sel.value)}.`);
  await refreshAll();
});

$("#global-filter")?.addEventListener("input", (e) => {
  state.searchQuery = e.target.value;
  if (state.dashboard) {
    renderApprovalQueue(state.dashboard.jobs);
    renderPipeline(state.dashboard.jobs);
    renderDiscoverTable(state.dashboard.jobs);
  }
});

$("#approval-filter")?.addEventListener("change", () => state.dashboard && renderApprovalQueue(state.dashboard.jobs));
$("#stage-filter")?.addEventListener("change", () => state.dashboard && renderPipeline(state.dashboard.jobs));

$("#btn-mode-table")?.addEventListener("click", () => {
  $("#btn-mode-table").setAttribute("aria-pressed", "true");
  $("#btn-mode-kanban").setAttribute("aria-pressed", "false");
  $("#pipeline-table-wrap").hidden = false;
  $("#pipeline-kanban").hidden = true;
});
$("#btn-mode-kanban")?.addEventListener("click", () => {
  $("#btn-mode-table").setAttribute("aria-pressed", "false");
  $("#btn-mode-kanban").setAttribute("aria-pressed", "true");
  $("#pipeline-table-wrap").hidden = true;
  $("#pipeline-kanban").hidden = false;
});

$("#btn-quick-import")?.addEventListener("click", () => $("#import-dialog").showModal());
$("#btn-close-import")?.addEventListener("click", () => $("#import-dialog").close());
$("#btn-cmd-palette")?.addEventListener("click", () => $("#cmd-dialog").showModal());
$("#btn-close-cmd")?.addEventListener("click", () => $("#cmd-dialog").close());
$("#btn-close-dialog")?.addEventListener("click", () => $("#review-dialog").close());

$("#cmd-list")?.addEventListener("click", async (e) => {
  const item = e.target.closest("[data-cmd]");
  if (!item) return;
  $("#cmd-dialog").close();
  const cmd = item.dataset.cmd;
  if (cmd === "run-autopilot") await triggerAutopilot();
  else if (cmd === "import-url") $("#import-dialog").showModal();
  else if (cmd.startsWith("go-")) switchView(cmd.replace("go-", ""));
});

$("#btn-run-autopilot-top")?.addEventListener("click", (e) => triggerAutopilot(e.currentTarget));
$("#btn-run-autopilot-now")?.addEventListener("click", (e) => triggerAutopilot(e.currentTarget));
$("#btn-empty-autopilot")?.addEventListener("click", (e) => triggerAutopilot(e.currentTarget));
$("#btn-empty-discover")?.addEventListener("click", () => switchView("discover"));
$("#btn-goto-discover-from-queue")?.addEventListener("click", () => switchView("discover"));

$("#import-url-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = $("#import-url-input").value.trim();
  if (!url) return;
  const btn = $("#btn-import-submit");
  btn.disabled = true;
  try {
    const res = await api("/api/jobs/import-url", { method: "POST", body: JSON.stringify({ url }) });
    if ($("#import-and-prepare").checked) {
      await api(`/api/jobs/${res.job_id}/prepare`, { method: "POST" });
      showToast("Imported & pre-filled into Approval Queue!");
      switchView("approval");
    } else {
      showToast("Imported job into Pipeline.");
    }
    $("#import-url-input").value = "";
    $("#import-dialog").close();
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

$("#discover-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#search-query").value.trim();
  if (!q) return;
  const btn = $("#btn-discover");
  btn.disabled = true;
  btn.textContent = "Searching…";
  try {
    const res = await api("/api/jobs/discover", {
      method: "POST",
      body: JSON.stringify({ query: q, max_per_source: Number($("#search-limit").value) }),
    });
    $("#source-stats").innerHTML = Object.entries(res.source_stats || {})
      .map(([src, info]) => `<span class="chip ${info.error ? "gap" : "good"}">${escapeHtml(src)}: ${info.count}</span>`)
      .join("");
    showToast(`Discovered & scored ${res.discovered_count} jobs.`);
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Search All Websites";
  }
});

$("#btn-batch-prepare")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const res = await api("/api/jobs/batch-prepare", { method: "POST", body: JSON.stringify({ limit: 5, min_score: 25 }) });
    showToast(`Pre-filled ${res.prepared_count} application(s)!`);
    await refreshAll();
    if (res.prepared_count > 0) switchView("approval");
  } finally {
    btn.disabled = false;
  }
});

$("#resume-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/resume", {
    method: "POST",
    body: JSON.stringify({ label: $("#resume-label").value.trim() || "My LaTeX Resume", raw_tex: $("#resume-tex").value }),
  });
  const previewUrl = window.__latexCompilerReady ? `/api/resume/pdf?t=${Date.now()}` : `/api/resume/print?t=${Date.now()}`;
  $("#resume-preview-frame").src = previewUrl;
  showToast("LaTeX resume saved, parsed & jobs re-scored.");
  await refreshAll();
});

$("#tex-file-upload")?.addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/resume/upload", { method: "POST", body: fd });
  if (res.ok) {
    const previewUrl = window.__latexCompilerReady ? `/api/resume/pdf?t=${Date.now()}` : `/api/resume/print?t=${Date.now()}`;
    $("#resume-preview-frame").src = previewUrl;
    showToast(`Uploaded ${file.name}`);
    await refreshAll();
  }
});

$("#btn-load-sample")?.addEventListener("click", async () => {
  const res = await api("/api/resume/sample");
  $("#resume-tex").value = res.raw_tex;
  $("#resume-label").value = "Sample Engineering Resume";
  showToast("Template loaded into editor.");
});

function setInlineStatus(el, message, ok = null) {
  if (!el) return;
  el.textContent = message;
  el.classList.remove("ok", "err");
  if (ok === true) el.classList.add("ok");
  else if (ok === false) el.classList.add("err");
}

$("#autopilot-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#btn-save-autopilot");
  const statusEl = $("#autopilot-status");
  btn.disabled = true;
  btn.textContent = "Saving…";
  setInlineStatus(statusEl, "Saving settings…", null);
  try {
    await api("/api/connections", {
      method: "PUT",
      body: JSON.stringify({
        autopilot_enabled: $("#ap-enabled").checked,
        autopilot_interval_minutes: Math.max(5, Number($("#ap-interval").value) || 60),
        min_match_score: Math.min(100, Math.max(0, Number($("#ap-min-score").value) || 40)),
        autopilot_max_prepare: Math.min(20, Math.max(1, Number($("#ap-max-prep").value) || 5)),
        autopilot_auto_submit: $("#ap-auto-submit").checked,
        autopilot_auto_submit_threshold: Math.min(100, Math.max(0, Number($("#ap-auto-thresh").value) || 92)),
        smtp_enabled: $("#smtp-enabled").checked,
        smtp_host: $("#smtp-host").value.trim(),
        smtp_port: Number($("#smtp-port").value) || 587,
        smtp_username: $("#smtp-user").value.trim(),
        smtp_password: $("#smtp-pass").value,
        notify_email: $("#smtp-to").value.trim(),
      }),
    });
    setInlineStatus(statusEl, "Saved.", true);
    showToast("Auto-Pilot & alert settings saved.");
    await refreshAll();
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Save Auto-Pilot settings";
  }
});

$("#btn-test-smtp")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const statusEl = $("#smtp-test-result");
  btn.disabled = true;
  setInlineStatus(statusEl, "Sending test email…", null);
  try {
    const res = await api("/api/connections/test-smtp", {
      method: "POST",
      body: JSON.stringify({
        smtp_host: $("#smtp-host").value.trim(),
        smtp_port: Number($("#smtp-port").value) || 587,
        smtp_username: $("#smtp-user").value.trim(),
        smtp_password: $("#smtp-pass").value,
        notify_email: $("#smtp-to").value.trim(),
      }),
    });
    setInlineStatus(statusEl, res.message, Boolean(res.ok));
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#credential-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const svcEl = $("#cred-service");
  if (!svcEl.value.trim()) {
    svcEl.setCustomValidity("Enter a site or service name.");
    svcEl.reportValidity();
    svcEl.focus();
    return;
  }
  const btn = $("#btn-save-credential");
  btn.disabled = true;
  btn.textContent = "Encrypting…";
  try {
    await api("/api/credentials", {
      method: "POST",
      body: JSON.stringify({
        service_name: svcEl.value.trim(),
        category: $("#cred-category").value,
        username: $("#cred-user").value.trim(),
        secret: $("#cred-secret").value,
        login_url: $("#cred-url").value.trim(),
      }),
    });
    svcEl.value = "";
    $("#cred-user").value = "";
    $("#cred-secret").value = "";
    $("#cred-url").value = "";
    showToast("Credential encrypted & stored.");
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Save encrypted credential";
  }
});

$("#cred-service")?.addEventListener("input", (e) => e.target.setCustomValidity(""));

$("#btn-launch-login")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const statusEl = $("#browser-login-status");
  btn.disabled = true;
  setInlineStatus(statusEl, "Opening Chromium session… sign in and close that browser window when done.", null);
  try {
    const res = await api("/api/browser/login-session", {
      method: "POST",
      body: JSON.stringify({ login_url: $("#login-session-url").value.trim() }),
    });
    setInlineStatus(statusEl, res.message, Boolean(res.ok));
    showToast(res.message);
    await refreshAll();
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

$("#profile-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const nameEl = $("#prof-name");
  const emailEl = $("#prof-email");
  if (!nameEl.value.trim() || !emailEl.checkValidity()) {
    form.reportValidity();
    if (!nameEl.value.trim()) nameEl.focus();
    else emailEl.focus();
    return;
  }
  const btn = $("#btn-save-profile");
  const statusEl = $("#profile-save-status");
  btn.disabled = true;
  btn.textContent = "Saving…";
  try {
    await api("/api/profile", {
      method: "PUT",
      body: JSON.stringify({
        full_name: nameEl.value.trim(),
        email: emailEl.value.trim(),
        phone: $("#prof-phone").value.trim(),
        location: $("#prof-location").value.trim(),
        linkedin_url: $("#prof-linkedin").value.trim(),
        github_url: $("#prof-github").value.trim(),
        portfolio_url: $("#prof-portfolio").value.trim(),
        years_experience: $("#prof-years").value.trim(),
        work_authorization: $("#prof-auth").value.trim(),
        requires_sponsorship: $("#prof-sponsor").value,
        salary_expectation: $("#prof-salary").value.trim(),
        notice_period: $("#prof-notice").value.trim(),
        target_roles: $("#prof-roles").value.trim(),
        preferred_locations: $("#prof-pref-loc").value.trim(),
        excluded_keywords: $("#prof-excluded").value.trim(),
        remote_only: $("#prof-remote-only").checked,
        custom_qa: { ...(state.dashboard?.profile?.custom_qa || {}), why_company: $("#prof-why").value.trim() },
      }),
    });
    setInlineStatus(statusEl, "Saved & jobs re-scored.", true);
    showToast("Profile saved & jobs re-scored.");
    await refreshAll();
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Save profile & re-score jobs";
  }
});

function gatherConnectionsPayload() {
  const splitCsv = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);
  return {
    llm_provider: $("#conn-provider").value,
    llm_model: $("#conn-model").value.trim(),
    llm_api_key: $("#conn-key").value.trim(),
    llm_base_url: $("#conn-base").value.trim(),
    enabled_sources: $$("#sources-checkboxes input[type='checkbox']:checked").map((c) => c.value),
    greenhouse_boards: splitCsv($("#conn-gh").value),
    lever_boards: splitCsv($("#conn-lever").value),
    ashby_boards: splitCsv($("#conn-ashby").value),
    smartrecruiters_boards: splitCsv($("#conn-sr").value),
    workable_boards: splitCsv($("#conn-workable").value),
    custom_feeds: splitCsv($("#conn-feeds").value),
    latex_compiler: $("#conn-latex").value,
    latex_custom_path: $("#conn-latex-path").value.trim(),
    browser_mode: $("#conn-browser").value,
    use_persistent_browser: $("#conn-persistent").checked,
    auto_screenshot: $("#conn-autoshot").checked,
  };
}

async function saveConnectionsWithButton(btn, idleLabel) {
  const statusEl = $("#connections-save-status");
  btn.disabled = true;
  btn.textContent = "Saving…";
  try {
    await api("/api/connections", { method: "PUT", body: JSON.stringify(gatherConnectionsPayload()) });
    setInlineStatus(statusEl, "Saved.", true);
    showToast("Settings saved.");
    await refreshAll();
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = idleLabel;
  }
}

$("#connections-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  await saveConnectionsWithButton($("#btn-save-connections"), "Save AI & preferences");
});

$("#boards-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  await saveConnectionsWithButton($("#btn-save-boards"), "Save boards & slugs");
});

$("#btn-test-llm")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const statusEl = $("#llm-test-result");
  btn.disabled = true;
  setInlineStatus(statusEl, "Testing connection…", null);
  try {
    const res = await api("/api/connections/test-llm", { method: "POST", body: JSON.stringify(gatherConnectionsPayload()) });
    setInlineStatus(statusEl, res.message, Boolean(res.ok));
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#btn-test-latex")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const statusEl = $("#latex-test-result");
  btn.disabled = true;
  setInlineStatus(statusEl, "Checking compiler…", null);
  try {
    const res = await api("/api/connections/test-latex", { method: "POST", body: JSON.stringify(gatherConnectionsPayload()) });
    setInlineStatus(statusEl, res.message, Boolean(res.ok));
  } catch (err) {
    setInlineStatus(statusEl, err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#btn-copy-bookmarklet")?.addEventListener("click", async (e) => {
  if (!state.activeBookmarklet) return;
  const btn = e.currentTarget;
  try {
    await navigator.clipboard.writeText(state.activeBookmarklet);
  } catch {}
  flashCopiedButton(btn, "Copy Bookmarklet");
  showToast("Bookmarklet copied! Create a browser bookmark and paste as the URL.");
});

$("#btn-copy-recruiter-note")?.addEventListener("click", async (e) => {
  const txt = $("#review-recruiter-note").value;
  if (!txt) return;
  const btn = e.currentTarget;
  try {
    await navigator.clipboard.writeText(txt);
  } catch {}
  flashCopiedButton(btn, "Copy Note");
  showToast("Recruiter outreach note copied.");
});

$("#btn-banner-connect-ai")?.addEventListener("click", () => {
  switchView("connections");
  activateSettingsTab($("#stab-ai"));
  $("#conn-provider")?.focus();
});

$("#btn-dialog-retailor")?.addEventListener("click", async (e) => {
  if (!state.activeJobId) return;
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "Tailoring…";
  try {
    await api(`/api/applications/${state.activeJobId}/retailor`, { method: "POST" });
    showToast("Re-tailored resume, cover letter, and form answers for this role.");
    await openReviewModal(state.activeJobId);
    await refreshAll();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Re-Tailor Everything";
  }
});

$("#btn-dialog-save")?.addEventListener("click", async () => {
  if (!state.activeJobId) return;
  await api(`/api/applications/${state.activeJobId}`, { method: "PUT", body: JSON.stringify(collectModalEdits()) });
  showToast("Saved edits.");
});

$("#btn-dialog-approve")?.addEventListener("click", async (e) => {
  if (!state.activeJobId) return;
  await api(`/api/applications/${state.activeJobId}`, { method: "PUT", body: JSON.stringify(collectModalEdits()) });
  await approveJob(state.activeJobId, e.currentTarget);
});

$("#btn-dialog-mark-submitted")?.addEventListener("click", async () => {
  if (!state.activeJobId) return;
  await api(`/api/applications/${state.activeJobId}/mark-submitted`, { method: "POST" });
  $("#review-dialog").close();
  showToast("Marked submitted.");
  await refreshAll();
});

$("#btn-dialog-reject")?.addEventListener("click", async () => {
  if (!state.activeJobId) return;
  await api(`/api/applications/${state.activeJobId}/reject`, { method: "POST" });
  $("#review-dialog").close();
  showToast("Application skipped.");
  await refreshAll();
});

$("#btn-monitor-all")?.addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "Checking all platforms…";
  try {
    const res = await api("/api/sources/monitor", { method: "POST" });
    showToast(`Monitored ${res.checked_count} job platforms.`);
    await refreshAll();
  } finally {
    btn.disabled = false;
    btn.textContent = "Check All Platforms Now";
  }
});

$("#add-source-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#new-src-name").value.trim();
  const website_url = $("#new-src-url").value.trim();
  if (!name || !website_url) return;
  await api("/api/sources", {
    method: "POST",
    body: JSON.stringify({
      name,
      website_url,
      adapter: $("#new-src-adapter").value,
      feed_url: $("#new-src-feed").value.trim(),
      category: "Custom Website",
      enabled: true,
    }),
  });
  $("#new-src-name").value = "";
  $("#new-src-url").value = "";
  $("#new-src-feed").value = "";
  showToast(`Added ${name} to Monitored Platforms.`);
  await refreshAll();
});

document.addEventListener("click", async (e) => {
  const chkBtn = e.target.closest("[data-check-source]");
  if (chkBtn) {
    chkBtn.disabled = true;
    try {
      const res = await api(`/api/sources/${chkBtn.dataset.checkSource}/check`, { method: "POST" });
      showToast(`${res.source_key}: ${res.status} (${res.latency_ms}ms, ${res.jobs_found} jobs)`);
      await refreshAll();
    } finally {
      chkBtn.disabled = false;
    }
    return;
  }
  const delSrc = e.target.closest("[data-del-source]");
  if (delSrc) {
    await api(`/api/sources/${delSrc.dataset.delSource}`, { method: "DELETE" });
    showToast("Platform removed.");
    await refreshAll();
  }
});

document.addEventListener("change", async (e) => {
  const tog = e.target.closest("[data-toggle-source]");
  if (!tog) return;
  await api(`/api/sources/${tog.dataset.toggleSource}`, {
    method: "PATCH",
    body: JSON.stringify({ enabled: tog.checked }),
  });
  showToast(`${tog.dataset.toggleSource} ${tog.checked ? "enabled" : "paused"}.`);
  await refreshAll();
});

function showAuthScreen() {
  state.user = null;
  $("#auth-screen").hidden = false;
  $("#app-shell").hidden = true;
}

function showWorkspace() {
  const shell = $("#app-shell");
  const entering = shell.hidden;
  $("#auth-screen").hidden = true;
  shell.hidden = false;
  if (entering) {
    shell.classList.add("workspace-enter");
    setTimeout(() => shell.classList.remove("workspace-enter"), 650);
  }
}

function setAuthMode(mode) {
  const isLogin = mode === "login";
  $("#btn-show-login").setAttribute("aria-pressed", String(isLogin));
  $("#btn-show-register").setAttribute("aria-pressed", String(!isLogin));
  $("#login-form").hidden = !isLogin;
  $("#register-form").hidden = isLogin;
  $("#auth-heading").textContent = isLogin ? "Sign in to your job workspace" : "Create your AutoJobApply account";
  $("#auth-error").hidden = true;
}

$("#btn-show-login")?.addEventListener("click", () => setAuthMode("login"));
$("#btn-show-register")?.addEventListener("click", () => setAuthMode("register"));

document.addEventListener("click", (e) => {
  const pwBtn = e.target.closest("[data-toggle-pw]");
  if (!pwBtn) return;
  const input = document.getElementById(pwBtn.dataset.togglePw);
  if (!input) return;
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  pwBtn.setAttribute("aria-pressed", String(show));
  pwBtn.textContent = show ? "Hide" : "Show";
  pwBtn.setAttribute("aria-label", show ? "Hide password" : "Show password");
});

$("#login-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("#auth-error");
  errEl.hidden = true;
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: $("#login-email").value.trim(),
        password: $("#login-password").value,
      }),
    });
    showWorkspace();
    await refreshAll();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
  }
});

$("#register-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("#auth-error");
  errEl.hidden = true;
  try {
    await api("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        full_name: $("#reg-name").value.trim(),
        email: $("#reg-email").value.trim(),
        password: $("#reg-password").value,
      }),
    });
    showWorkspace();
    await refreshAll();
    showToast("Account created! Your LaTeX studio and 16 monitored job platforms are ready.");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
  }
});

$("#btn-logout")?.addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  showAuthScreen();
  showToast("Signed out.");
});

async function bootstrapAuth() {
  syncThemeUI();
  try {
    const me = await api("/api/auth/me");
    state.user = me.user;
    showWorkspace();
    await refreshAll();
  } catch {
    showAuthScreen();
  }
}

bootstrapAuth();
