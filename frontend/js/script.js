(() => {
  "use strict";

  const ROLE_LABELS = {
    student: "Student",
    teacher: "Teacher",
    admin: "Admin",
    safeguarding_officer: "Safeguarding Officer",
  };

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, val] of Object.entries(attrs)) {
      if (val === undefined || val === null) continue;
      if (key === "className") {
        node.className = val;
      } else if (key === "text") {
        node.textContent = String(val);
      } else if (key.startsWith("on") && typeof val === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), val);
      } else {
        node.setAttribute(key, String(val));
      }
    }
    for (const child of Array.isArray(children) ? children : [children]) {
      if (child === null || child === undefined) continue;
      if (typeof child === "string" || typeof child === "number") {
        node.appendChild(document.createTextNode(String(child)));
      } else {
        node.appendChild(child);
      }
    }
    return node;
  }

  function formatUtc(isoString) {
    if (!isoString) return "—";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    return d.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function statusBadge(statusText) {
    const slug = String(statusText || "").toLowerCase().replace(/\s+/g, "-");
    return el("span", { className: `status-badge badge-${slug}`, text: statusText });
  }

  function showBanner(container, type, title, message) {
    if (!container) return;
    container.innerHTML = "";
    const box = el("div", { className: `alert alert-${type}`, role: "alert" }, [
      title ? el("strong", { text: title }) : null,
      el("span", { text: message }),
    ]);
    container.appendChild(box);
    container.classList.remove("hidden");
  }

  function clearBanner(container) {
    if (!container) return;
    container.innerHTML = "";
    container.classList.add("hidden");
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      ...options,
    });
    if (res.status === 401 && !url.startsWith("/api/auth/login")) {
      window.location.href = "/login";
      throw new Error("Session expired. Redirecting to login.");
    }
    let data = null;
    const contentType = res.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await res.json();
    }
    if (!res.ok) {
      const detail =
        (data && (data.detail || data.message)) || `Request failed (${res.status})`;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data;
  }

  async function initSessionHeader() {
    const nameEl = document.getElementById("navUserName");
    const roleEl = document.getElementById("navRoleBadge");
    const logoutBtn = document.getElementById("logoutBtn");

    if (logoutBtn) {
      logoutBtn.addEventListener("click", async () => {
        logoutBtn.disabled = true;
        try {
          await fetch("/api/auth/logout", {
            method: "POST",
            credentials: "same-origin",
          });
        } finally {
          window.location.href = "/login";
        }
      });
    }

    if (!nameEl && !roleEl) return null;
    try {
      const data = await apiFetch("/api/auth/me");
      const user = data.user;
      if (nameEl) nameEl.textContent = user.full_name;
      if (roleEl) roleEl.textContent = ROLE_LABELS[user.role] || user.role;
      return user;
    } catch (_err) {
      return null;
    }
  }

  /* ---------------- LOGIN PAGE ---------------- */
  function initLoginPage() {
    const form = document.getElementById("loginForm");
    const emailInput = document.getElementById("email");
    const passwordInput = document.getElementById("password");
    const feedback = document.getElementById("loginFeedback");
    const submitBtn = document.getElementById("loginSubmitBtn");

    document.querySelectorAll("[data-demo-email]").forEach((btn) => {
      btn.addEventListener("click", () => {
        emailInput.value = btn.getAttribute("data-demo-email") || "";
        passwordInput.value = btn.getAttribute("data-demo-password") || "";
        clearBanner(feedback);
        emailInput.focus();
      });
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearBanner(feedback);
      submitBtn.disabled = true;
      try {
        const result = await apiFetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email: emailInput.value.trim(),
            password: passwordInput.value,
          }),
        });
        window.location.href = result.redirect_url || "/home";
      } catch (err) {
        showBanner(feedback, "danger", "Sign-in failed", err.message);
        submitBtn.disabled = false;
      }
    });
  }

  /* ---------------- HOME PAGE ---------------- */
  async function initHomePage() {
    const user = await initSessionHeader();
    const greeting = document.getElementById("homeGreeting");
    if (user && greeting) {
      greeting.textContent = `Welcome, ${user.full_name} (${ROLE_LABELS[user.role] || user.role})`;
    }
  }

  /* ---------------- REPORT ORDINARY ISSUE PAGE ---------------- */
  async function initReportPage() {
    await initSessionHeader();
    const form = document.getElementById("reportForm");
    const categorySel = document.getElementById("category");
    const titleInput = document.getElementById("title");
    const descInput = document.getElementById("description");
    const locInput = document.getElementById("location");
    const fileInput = document.getElementById("attachment");
    const feedback = document.getElementById("reportFeedback");
    const submitBtn = document.getElementById("reportSubmitBtn");

    const params = new URLSearchParams(window.location.search);
    const preCategory = params.get("category");
    if (preCategory && [...categorySel.options].some((o) => o.value === preCategory)) {
      categorySel.value = preCategory;
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearBanner(feedback);

      if (fileInput.files && fileInput.files[0]) {
        const f = fileInput.files[0];
        if (f.size > 5 * 1024 * 1024) {
          showBanner(feedback, "danger", "File too large", "Image attachment must be 5 MB or less.");
          return;
        }
      }

      submitBtn.disabled = true;
      try {
        const fd = new FormData();
        fd.append("category", categorySel.value);
        fd.append("title", titleInput.value.trim());
        fd.append("description", descInput.value.trim());
        fd.append("location", locInput.value.trim());
        if (fileInput.files && fileInput.files[0]) {
          fd.append("attachment", fileInput.files[0]);
        }

        const data = await apiFetch("/api/tickets", { method: "POST", body: fd });
        form.reset();
        feedback.innerHTML = "";
        const box = el("div", { className: "alert alert-success", role: "status" }, [
          el("strong", { text: "Issue Submitted Successfully" }),
          el("span", { text: `Ticket Reference ID: ${data.ticket.ticket_code}. ` }),
          el("a", { href: "/track", text: "Track your ticket status →" }),
        ]);
        feedback.appendChild(box);
        feedback.classList.remove("hidden");
      } catch (err) {
        showBanner(feedback, "danger", "Submission error", err.message);
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  /* ---------------- SOLUTIONS PAGE ---------------- */
  const SOLUTIONS_DATA = [
    {
      category: "Hardware",
      title: "Desktop / Lab PC Will Not Power On",
      safety: "Do NOT open the power supply unit, desktop tower casing, or wall electrical outlet.",
      checks: [
        "Verify the monitor power LED is on and the display cable (HDMI/DisplayPort) is firmly seated.",
        "Confirm the power strip switch is turned on without unplugging shared lab equipment.",
        "Try pressing the workstation power button once and wait 10 seconds.",
      ],
      whenToReport: "Submit a Hardware ticket if the PC shows no lights, beeps repeatedly, or smells hot.",
    },
    {
      category: "Hardware",
      title: "Classroom Projector or Smartboard No Signal",
      safety: "Never climb onto desks or attempt to dismount ceiling projectors or power wiring.",
      checks: [
        "Check that the projector wall control panel is powered on and set to the matching HDMI/USB-C input.",
        "Confirm your laptop display mode (Win+P on Windows or Displays on macOS) is set to Duplicate or Extend.",
        "Test with the backup HDMI cable provided at the lectern if available.",
      ],
      whenToReport: "Submit a Hardware ticket if the lamp blinks red, image is distorted, or no signal persists.",
    },
    {
      category: "Software",
      title: "LMS / Campus Portal Login or Course Access Error",
      safety: "Never share your college password or MFA codes with anyone, including classmates or callers.",
      checks: [
        "Refresh your browser session, clear site cookies for the LMS, or try an incognito window.",
        "Verify your college email address spelling and check if Caps Lock is enabled.",
        "Confirm the browser is updated to a current supported version.",
      ],
      whenToReport: "Submit a Software ticket with the exact error text and course code if access remains blocked.",
    },
    {
      category: "Software",
      title: "Licensed Lab Software Crashes or Missing License",
      safety: "Do not install unverified cracks, scripts, or third-party patches onto lab machines.",
      checks: [
        "Save work frequently and restart the application cleanly.",
        "Verify you are signed into the licensed campus workstation profile.",
        "Check whether another instance of the program is frozen in the background.",
      ],
      whenToReport: "Submit a Software ticket specifying the lab room number and application name.",
    },
    {
      category: "Network",
      title: "Campus Wi-Fi Connected Without Internet",
      safety: "Do not tamper with wall Ethernet jacks, patch panels, or ceiling wireless access points.",
      checks: [
        "Toggle Wi-Fi off for 10 seconds and reconnect to the official campus SSID.",
        "Forget the network profile and sign in again with your college credentials.",
        "Check if other students in the same room also lose connectivity.",
      ],
      whenToReport: "Submit a Network ticket including building, floor, room number, and device OS.",
    },
    {
      category: "Equipment",
      title: "Laboratory Instrument or Shared AV Mic Failure",
      safety: "STOP immediately if a lab device sparks, leaks, or overheats. Never open lab machinery housings.",
      checks: [
        "Confirm wireless microphone batteries are seated properly or swap from the charging dock.",
        "Check external mute buttons and room speaker volume controls.",
        "Review the posted quick-start card beside the lab bench.",
      ],
      whenToReport: "Submit an Equipment ticket before the next scheduled lab session.",
    },
    {
      category: "Facility",
      title: "Lighting, HVAC, Plumbing, or Door Access Issue",
      safety: "NEVER touch exposed wiring, open electrical breaker panels, or force jammed fire doors.",
      checks: [
        "Confirm wall light switches or thermostat occupancy buttons are engaged.",
        "If water is leaking near electrical outlets, keep clear of the area immediately.",
        "Note the exact room number, wing, and floor for maintenance dispatch.",
      ],
      whenToReport: "Submit a Facility ticket immediately; for urgent hazards notify Campus Security directly.",
    },
  ];

  async function initSolutionsPage() {
    await initSessionHeader();
    const listEl = document.getElementById("solutionsList");
    const searchEl = document.getElementById("solutionSearch");
    const tabs = document.querySelectorAll("[data-sol-tab]");
    let activeCategory = "All";

    function render() {
      const q = (searchEl.value || "").trim().toLowerCase();
      listEl.innerHTML = "";
      const filtered = SOLUTIONS_DATA.filter((item) => {
        const catOk = activeCategory === "All" || item.category === activeCategory;
        const textOk =
          !q ||
          item.title.toLowerCase().includes(q) ||
          item.category.toLowerCase().includes(q) ||
          item.whenToReport.toLowerCase().includes(q) ||
          item.checks.some((c) => c.toLowerCase().includes(q));
        return catOk && textOk;
      });

      if (!filtered.length) {
        listEl.appendChild(
          el("div", { className: "empty-state", text: "No troubleshooting guides match your search." })
        );
        return;
      }

      for (const item of filtered) {
        const card = el("article", { className: "card" }, [
          el("div", { className: "ticket-item-header" }, [
            el("h3", { style: "margin:0;color:var(--navy)", text: item.title }),
            el("span", { className: "code-pill", text: item.category }),
          ]),
          el("div", { className: "alert alert-warning", style: "margin-bottom:0.75rem" }, [
            el("strong", { text: "Safety Precaution" }),
            el("span", { text: item.safety }),
          ]),
          el("strong", { style: "font-size:0.9rem", text: "Basic Checks:" }),
          el(
            "ol",
            { className: "solution-steps" },
            item.checks.map((step) => el("li", { text: step }))
          ),
          el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0.75rem;margin-top:0.5rem" }, [
            el("span", { style: "font-size:0.88rem;color:var(--text-muted)", text: item.whenToReport }),
            el("a", {
              className: "btn btn-primary btn-sm",
              href: `/report?category=${encodeURIComponent(item.category)}`,
              text: "Submit a Ticket",
            }),
          ]),
        ]);
        listEl.appendChild(card);
      }
    }

    tabs.forEach((btn) => {
      btn.addEventListener("click", () => {
        tabs.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        activeCategory = btn.getAttribute("data-sol-tab") || "All";
        render();
      });
    });

    searchEl.addEventListener("input", render);
    render();
  }

  /* ---------------- TRACK TICKETS PAGE ---------------- */
  async function initTrackPage() {
    await initSessionHeader();
    const listEl = document.getElementById("trackList");
    const searchEl = document.getElementById("trackSearch");
    const catSel = document.getElementById("trackCategory");
    const statusSel = document.getElementById("trackStatus");
    const feedback = document.getElementById("trackFeedback");

    async function loadTickets() {
      clearBanner(feedback);
      const params = new URLSearchParams();
      if (searchEl.value.trim()) params.set("q", searchEl.value.trim());
      if (catSel.value) params.set("category", catSel.value);
      if (statusSel.value) params.set("status", statusSel.value);

      try {
        const data = await apiFetch(`/api/tickets?${params.toString()}`);
        renderTickets(data.tickets || []);
      } catch (err) {
        showBanner(feedback, "danger", "Could not load tickets", err.message);
      }
    }

    function renderTickets(tickets) {
      listEl.innerHTML = "";
      if (!tickets.length) {
        listEl.appendChild(
          el("div", { className: "empty-state" }, [
            el("p", { style: "margin:0 0 0.75rem", text: "No ordinary tickets found matching your filters." }),
            el("a", { className: "btn btn-primary btn-sm", href: "/report", text: "Report a New Issue" }),
          ])
        );
        return;
      }

      for (const t of tickets) {
        const historyItems = (t.status_history || []).map((h) =>
          el("li", {}, [
            el("strong", {
              text: h.old_status ? `${h.old_status} → ${h.new_status}` : `Created (${h.new_status})`,
            }),
            el("span", { text: ` — ${formatUtc(h.changed_at)} by ${h.changed_by_name}` }),
            h.reason ? el("div", { style: "color:var(--text-muted)", text: `Reason: ${h.reason}` }) : null,
          ])
        );

        const notesSection =
          t.resolution_notes && t.resolution_notes.length
            ? el("div", { style: "margin-top:0.85rem" }, [
                el("strong", { style: "font-size:0.88rem", text: "Resolution Notes:" }),
                el(
                  "div",
                  { className: "notes-list" },
                  t.resolution_notes.map((n) =>
                    el("div", { className: "note-box" }, [
                      el("div", { text: n.note }),
                      el("small", {
                        style: "color:var(--text-muted)",
                        text: `${n.author_name} • ${formatUtc(n.created_at)}`,
                      }),
                    ])
                  )
                ),
              ])
            : null;

        const attachmentEl = t.has_attachment
          ? el("div", { style: "margin-top:0.6rem" }, [
              el("a", {
                href: t.attachment_url,
                target: "_blank",
                rel: "noopener",
                className: "btn btn-secondary btn-sm",
                text: `View Attachment (${t.attachment_original_name || "image"})`,
              }),
            ])
          : null;

        const card = el("article", { className: "ticket-item" }, [
          el("div", { className: "ticket-item-header" }, [
            el("div", {}, [
              el("span", { className: "code-pill", text: t.ticket_code }),
              el("h3", { style: "margin:0.4rem 0 0;font-size:1.05rem;color:var(--navy)", text: t.title }),
            ]),
            statusBadge(t.status),
          ]),
          el("div", { className: "ticket-meta" }, [
            el("span", { text: `Category: ${t.category}` }),
            el("span", { text: `Location: ${t.location}` }),
            el("span", { text: `Submitted: ${formatUtc(t.created_at)}` }),
            el("span", {
              text: `Assigned Technician: ${t.assigned_technician_name || "Unassigned"}`,
            }),
          ]),
          el("p", { style: "margin:0 0 0.75rem;font-size:0.93rem", text: t.description }),
          attachmentEl,
          el("div", { style: "margin-top:0.85rem" }, [
            el("strong", { style: "font-size:0.88rem", text: "Status History:" }),
            el("ul", { className: "timeline" }, historyItems),
          ]),
          notesSection,
        ]);
        listEl.appendChild(card);
      }
    }

    searchEl.addEventListener("input", loadTickets);
    catSel.addEventListener("change", loadTickets);
    statusSel.addEventListener("change", loadTickets);
    document.getElementById("trackRefreshBtn").addEventListener("click", loadTickets);
    loadTickets();
  }

  /* ---------------- CONFIDENTIAL VAWG / VAB REPORTING ---------------- */
  async function initConfidentialReportPage(caseType) {
    await initSessionHeader();
    const form = document.getElementById("confidentialForm");
    const omitCheckbox = document.getElementById("omitIdentity");
    const summaryInput = document.getElementById("incidentSummary");
    const locationInput = document.getElementById("incidentLocation");
    const dateInput = document.getElementById("incidentDatetime");
    const safetyInput = document.getElementById("immediateSafetyNote");
    const feedback = document.getElementById("confidentialFeedback");
    const submitBtn = document.getElementById("confidentialSubmitBtn");

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearBanner(feedback);
      submitBtn.disabled = true;
      try {
        const data = await apiFetch("/api/confidential-reports", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            case_type: caseType,
            omit_identity: Boolean(omitCheckbox.checked),
            incident_summary: summaryInput.value.trim(),
            incident_location: locationInput.value.trim() || null,
            incident_datetime_text: dateInput.value.trim() || null,
            immediate_safety_note: safetyInput.value.trim() || null,
          }),
        });
        form.reset();
        showBanner(
          feedback,
          "success",
          "Confidential Report Recorded",
          `Reference: ${data.case.case_code}. Identity omitted from saved record: ${
            data.case.is_identity_omitted ? "Yes" : "No"
          }. Only Authorised Safeguarding Officers can view this report.`
        );
      } catch (err) {
        showBanner(feedback, "danger", "Could not submit report", err.message);
      } finally {
        submitBtn.disabled = false;
      }
    });
  }

  /* ---------------- ADMIN DASHBOARD ---------------- */
  async function initAdminPage() {
    await initSessionHeader();
    const feedback = document.getElementById("adminFeedback");
    const tableBody = document.getElementById("adminTicketsBody");
    const searchEl = document.getElementById("adminSearch");
    const catSel = document.getElementById("adminCategory");
    const statusSel = document.getElementById("adminStatus");

    const modal = document.getElementById("adminModal");
    const modalFeedback = document.getElementById("adminModalFeedback");
    const closeModalBtn = document.getElementById("adminModalClose");

    let technicians = [];
    let currentTicket = null;

    async function loadStats() {
      const s = await apiFetch("/api/admin/stats");
      document.getElementById("statTotal").textContent = s.total_reports;
      document.getElementById("statOpen").textContent = s.open_count;
      document.getElementById("statAssigned").textContent = s.assigned_count;
      document.getElementById("statInProgress").textContent = s.in_progress_count;
      document.getElementById("statResolved").textContent = s.resolved_count;
      document.getElementById("statAvgResolution").textContent = s.average_resolution_display || "N/A";
    }

    async function loadTechnicians() {
      const data = await apiFetch("/api/admin/technicians");
      technicians = data.technicians || [];
      const sel = document.getElementById("modalTechSelect");
      sel.innerHTML = "";
      sel.appendChild(el("option", { value: "", text: "-- Select Technician --" }));
      for (const tech of technicians) {
        sel.appendChild(
          el("option", {
            value: tech.id,
            text: `${tech.full_name} (${tech.specialty})`,
          })
        );
      }
    }

    async function loadTickets() {
      clearBanner(feedback);
      const params = new URLSearchParams();
      if (searchEl.value.trim()) params.set("q", searchEl.value.trim());
      if (catSel.value) params.set("category", catSel.value);
      if (statusSel.value) params.set("status", statusSel.value);

      try {
        const data = await apiFetch(`/api/admin/tickets?${params.toString()}`);
        renderTable(data.tickets || []);
      } catch (err) {
        showBanner(feedback, "danger", "Failed to load ordinary tickets", err.message);
      }
    }

    function renderTable(tickets) {
      tableBody.innerHTML = "";
      if (!tickets.length) {
        const row = el("tr", {}, [
          el("td", {
            colspan: "8",
            style: "text-align:center;color:var(--text-muted);padding:1.5rem",
            text: "No ordinary campus tickets found.",
          }),
        ]);
        tableBody.appendChild(row);
        return;
      }

      for (const t of tickets) {
        const tr = el("tr", {}, [
          el("td", {}, el("span", { className: "code-pill", text: t.ticket_code })),
          el("td", { text: t.category }),
          el("td", { text: t.title }),
          el("td", { text: `${t.reporter_name} (${t.reporter_role})` }),
          el("td", { text: t.location }),
          el("td", {}, statusBadge(t.status)),
          el("td", { text: t.assigned_technician_name || "Unassigned" }),
          el("td", {}, [
            el("button", {
              type: "button",
              className: "btn btn-primary btn-sm",
              text: "Manage",
              onClick: () => openTicketModal(t.id),
            }),
          ]),
        ]);
        tableBody.appendChild(tr);
      }
    }

    function populateModal(t) {
      currentTicket = t;
      clearBanner(modalFeedback);
      document.getElementById("modalTicketCode").textContent = t.ticket_code;
      document.getElementById("modalTicketTitle").textContent = t.title;
      document.getElementById("modalTicketMeta").textContent =
        `${t.category} • ${t.location} • Reporter: ${t.reporter_name} (${t.reporter_email}) • Created: ${formatUtc(t.created_at)}`;
      document.getElementById("modalTicketDesc").textContent = t.description;

      const statusWrap = document.getElementById("modalStatusBadge");
      statusWrap.innerHTML = "";
      statusWrap.appendChild(statusBadge(t.status));

      const attachWrap = document.getElementById("modalAttachmentWrap");
      attachWrap.innerHTML = "";
      if (t.has_attachment) {
        attachWrap.appendChild(el("strong", { style: "font-size:0.86rem;display:block", text: "Attachment:" }));
        attachWrap.appendChild(
          el("img", {
            src: t.attachment_url,
            alt: t.attachment_original_name || "Ticket attachment",
            className: "attachment-preview",
          })
        );
        attachWrap.appendChild(
          el("div", { style: "margin-top:0.35rem" }, [
            el("a", {
              href: t.attachment_url,
              target: "_blank",
              rel: "noopener",
              text: `Open full image (${t.attachment_original_name || "attachment"})`,
            }),
          ])
        );
      }

      document.getElementById("modalTechSelect").value = t.assigned_technician_id ? String(t.assigned_technician_id) : "";
      document.getElementById("modalReasonInput").value = "";

      const statusSelModal = document.getElementById("modalStatusSelect");
      statusSelModal.innerHTML = "";
      const optionsByStatus = {
        Open: ["Assigned"],
        Assigned: ["In Progress"],
        "In Progress": ["Resolved"],
        Resolved: ["Open", "Assigned"],
      };
      const nextOpts = optionsByStatus[t.status] || [];
      for (const s of nextOpts) {
        statusSelModal.appendChild(el("option", { value: s, text: s }));
      }

      const histList = document.getElementById("modalHistoryList");
      histList.innerHTML = "";
      for (const h of t.status_history || []) {
        histList.appendChild(
          el("li", {}, [
            el("strong", {
              text: h.old_status ? `${h.old_status} → ${h.new_status}` : `Created (${h.new_status})`,
            }),
            el("span", { text: ` • ${formatUtc(h.changed_at)} by ${h.changed_by_name}` }),
            h.reason ? el("div", { style: "color:var(--text-muted)", text: `Reason: ${h.reason}` }) : null,
          ])
        );
      }

      const notesList = document.getElementById("modalNotesList");
      notesList.innerHTML = "";
      if (!(t.resolution_notes && t.resolution_notes.length)) {
        notesList.appendChild(el("p", { style: "color:var(--text-muted);font-size:0.86rem;margin:0", text: "No resolution notes yet." }));
      } else {
        for (const n of t.resolution_notes) {
          notesList.appendChild(
            el("div", { className: "note-box" }, [
              el("div", { text: n.note }),
              el("small", { style: "color:var(--text-muted)", text: `${n.author_name} • ${formatUtc(n.created_at)}` }),
            ])
          );
        }
      }
      modal.classList.remove("hidden");
    }

    async function openTicketModal(ticketId) {
      try {
        const data = await apiFetch(`/api/admin/tickets/${ticketId}`);
        populateModal(data.ticket);
      } catch (err) {
        showBanner(feedback, "danger", "Unable to open ticket", err.message);
      }
    }

    closeModalBtn.addEventListener("click", () => modal.classList.add("hidden"));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });

    document.getElementById("modalAssignBtn").addEventListener("click", async () => {
      if (!currentTicket) return;
      clearBanner(modalFeedback);
      const techId = Number(document.getElementById("modalTechSelect").value);
      const reason = document.getElementById("modalReasonInput").value.trim();
      if (!techId) {
        showBanner(modalFeedback, "warning", "Select Technician", "Please choose a technician first.");
        return;
      }
      try {
        const data = await apiFetch(`/api/admin/tickets/${currentTicket.id}/assign`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ technician_id: techId, reason: reason || null }),
        });
        populateModal(data.ticket);
        showBanner(modalFeedback, "success", "Updated", data.message);
        await Promise.all([loadStats(), loadTickets()]);
      } catch (err) {
        showBanner(modalFeedback, "danger", "Assignment error", err.message);
      }
    });

    document.getElementById("modalStatusBtn").addEventListener("click", async () => {
      if (!currentTicket) return;
      clearBanner(modalFeedback);
      const nextStatus = document.getElementById("modalStatusSelect").value;
      const techVal = document.getElementById("modalTechSelect").value;
      const reason = document.getElementById("modalReasonInput").value.trim();
      try {
        const payload = {
          status: nextStatus,
          reason: reason || null,
          technician_id: techVal ? Number(techVal) : null,
        };
        const data = await apiFetch(`/api/admin/tickets/${currentTicket.id}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        populateModal(data.ticket);
        showBanner(modalFeedback, "success", "Status Updated", data.message);
        await Promise.all([loadStats(), loadTickets()]);
      } catch (err) {
        showBanner(modalFeedback, "danger", "Workflow error", err.message);
      }
    });

    document.getElementById("modalAddNoteBtn").addEventListener("click", async () => {
      if (!currentTicket) return;
      clearBanner(modalFeedback);
      const noteInput = document.getElementById("modalNewNoteInput");
      const noteText = noteInput.value.trim();
      if (noteText.length < 2) {
        showBanner(modalFeedback, "warning", "Note required", "Enter at least 2 characters.");
        return;
      }
      try {
        const data = await apiFetch(`/api/admin/tickets/${currentTicket.id}/notes`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ note: noteText }),
        });
        noteInput.value = "";
        populateModal(data.ticket);
        showBanner(modalFeedback, "success", "Note Added", data.message);
        await loadTickets();
      } catch (err) {
        showBanner(modalFeedback, "danger", "Could not save note", err.message);
      }
    });

    searchEl.addEventListener("input", loadTickets);
    catSel.addEventListener("change", loadTickets);
    statusSel.addEventListener("change", loadTickets);
    document.getElementById("adminRefreshBtn").addEventListener("click", () => {
      loadStats();
      loadTickets();
    });

    await Promise.all([loadStats(), loadTechnicians(), loadTickets()]);
  }

  /* ---------------- SAFEGUARDING OFFICER DASHBOARD ---------------- */
  async function initSafeguardingPage() {
    await initSessionHeader();
    const feedback = document.getElementById("sgFeedback");
    const casesBody = document.getElementById("sgCasesBody");
    const auditBody = document.getElementById("sgAuditBody");
    const typeSel = document.getElementById("sgTypeFilter");
    const statusSel = document.getElementById("sgStatusFilter");
    const searchEl = document.getElementById("sgSearch");

    const modal = document.getElementById("sgModal");
    const modalFeedback = document.getElementById("sgModalFeedback");
    let currentCase = null;

    async function loadCases() {
      clearBanner(feedback);
      const params = new URLSearchParams();
      if (typeSel.value) params.set("case_type", typeSel.value);
      if (statusSel.value) params.set("status", statusSel.value);
      if (searchEl.value.trim()) params.set("q", searchEl.value.trim());

      try {
        const data = await apiFetch(`/api/safeguarding/cases?${params.toString()}`);
        renderCases(data.cases || []);
        await loadAudit();
      } catch (err) {
        showBanner(feedback, "danger", "Unable to load confidential cases", err.message);
      }
    }

    async function loadAudit() {
      try {
        const data = await apiFetch("/api/safeguarding/audit");
        renderAudit(data.audit_entries || []);
      } catch (_err) {
        /* handled gracefully */
      }
    }

    function renderCases(cases) {
      casesBody.innerHTML = "";
      if (!cases.length) {
        casesBody.appendChild(
          el("tr", {}, [
            el("td", {
              colspan: "6",
              style: "text-align:center;color:var(--text-muted);padding:1.4rem",
              text: "No confidential cases match your filters.",
            }),
          ])
        );
        return;
      }

      for (const c of cases) {
        casesBody.appendChild(
          el("tr", {}, [
            el("td", {}, el("span", { className: "code-pill", text: c.case_code })),
            el("td", { text: c.case_type }),
            el("td", { text: c.reporter_display }),
            el("td", {}, statusBadge(c.status)),
            el("td", { text: formatUtc(c.created_at) }),
            el("td", {}, [
              el("button", {
                type: "button",
                className: "btn btn-safeguard btn-sm",
                text: "Review Case",
                onClick: () => openCaseModal(c.id),
              }),
            ]),
          ])
        );
      }
    }

    function renderAudit(entries) {
      auditBody.innerHTML = "";
      if (!entries.length) {
        auditBody.appendChild(
          el("tr", {}, [
            el("td", {
              colspan: "5",
              style: "text-align:center;color:var(--text-muted);padding:1rem",
              text: "No audit records yet.",
            }),
          ])
        );
        return;
      }
      for (const a of entries) {
        auditBody.appendChild(
          el("tr", {}, [
            el("td", { text: formatUtc(a.accessed_at) }),
            el("td", { text: a.officer_name }),
            el("td", {}, el("span", { className: "code-pill", text: a.action })),
            el("td", { text: a.case_code || "—" }),
            el("td", { text: a.details || "—" }),
          ])
        );
      }
    }

    async function openCaseModal(caseId) {
      clearBanner(modalFeedback);
      try {
        const data = await apiFetch(`/api/safeguarding/cases/${caseId}`);
        const c = data.case;
        currentCase = c;
        document.getElementById("sgModalCode").textContent = `${c.case_code} (${c.case_type})`;
        document.getElementById("sgModalReporter").textContent = c.reporter_display;
        document.getElementById("sgModalLocation").textContent = c.incident_location || "Not specified";
        document.getElementById("sgModalTime").textContent = c.incident_datetime_text || "Not specified";
        document.getElementById("sgModalSummary").textContent = c.incident_summary;
        document.getElementById("sgModalSafety").textContent = c.immediate_safety_note || "None provided";
        document.getElementById("sgModalStatus").value = c.status;
        document.getElementById("sgModalNotes").value = c.officer_notes || "";
        modal.classList.remove("hidden");
        await loadAudit();
      } catch (err) {
        showBanner(feedback, "danger", "Failed to open case", err.message);
      }
    }

    document.getElementById("sgModalClose").addEventListener("click", () => modal.classList.add("hidden"));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });

    document.getElementById("sgSaveBtn").addEventListener("click", async () => {
      if (!currentCase) return;
      clearBanner(modalFeedback);
      try {
        const data = await apiFetch(`/api/safeguarding/cases/${currentCase.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            status: document.getElementById("sgModalStatus").value,
            officer_notes: document.getElementById("sgModalNotes").value.trim() || null,
          }),
        });
        currentCase = data.case;
        showBanner(modalFeedback, "success", "Case Updated", data.message);
        await loadCases();
      } catch (err) {
        showBanner(modalFeedback, "danger", "Update failed", err.message);
      }
    });

    typeSel.addEventListener("change", loadCases);
    statusSel.addEventListener("change", loadCases);
    searchEl.addEventListener("input", loadCases);
    document.getElementById("sgRefreshBtn").addEventListener("click", loadCases);

    await loadCases();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const page = document.body.dataset.page;
    if (page === "login") initLoginPage();
    else if (page === "home") initHomePage();
    else if (page === "report") initReportPage();
    else if (page === "solutions") initSolutionsPage();
    else if (page === "track") initTrackPage();
    else if (page === "report-vawg") initConfidentialReportPage("VAWG");
    else if (page === "report-vab") initConfidentialReportPage("VAB");
    else if (page === "admin") initAdminPage();
    else if (page === "safeguarding") initSafeguardingPage();
  });
})();
