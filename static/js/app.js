(function (global) {
  "use strict";

  const TOKEN_KEY = "vsf_token";
  const USER_KEY = "vsf_user";
  const AUTH_TS_KEY = "vsf_auth_ts";
  const REM_DUE_KEY = "vsf_rem_due";
  const REM_TS_KEY = "vsf_rem_ts";

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || "";
  }

  function getUser() {
    try {
      const raw = localStorage.getItem(USER_KEY) || sessionStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }

  function saveAuth(token, user, remember) {
    clearAuth();
    const store = remember ? localStorage : sessionStorage;
    store.setItem(TOKEN_KEY, token);
    store.setItem(USER_KEY, JSON.stringify(user));
    sessionStorage.setItem(AUTH_TS_KEY, String(Date.now()));
  }

  function clearAuth() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
    sessionStorage.removeItem(AUTH_TS_KEY);
    sessionStorage.removeItem(REM_DUE_KEY);
    sessionStorage.removeItem(REM_TS_KEY);
  }

  async function apiFetch(url, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({}, opts.headers || {});
    const token = getToken();
    if (token) {
      headers["Authorization"] = "Bearer " + token;
    }
    if (opts.body && typeof opts.body === "string" && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    opts.headers = headers;

    const res = await fetch(url, opts);
    if (res.status === 401 && !opts.skipAuthRedirect) {
      clearAuth();
      window.location.href = "/";
      throw new Error("Session expired. Please log in again.");
    }
    return res;
  }

  async function requireAuth(allowedRoles) {
    const token = getToken();
    if (!token) {
      window.location.href = "/";
      return null;
    }
    const cachedUser = getUser();
    const lastTs = Number(sessionStorage.getItem(AUTH_TS_KEY) || 0);
    if (cachedUser) {
      if (allowedRoles && allowedRoles.length && allowedRoles.indexOf(cachedUser.role) === -1) {
        window.location.href = "/dashboard";
        return null;
      }
      // Refresh session metadata in background without blocking page render or primary data fetch
      if (Date.now() - lastTs > 120000) {
        apiFetch("/api/auth/me", { skipAuthRedirect: true })
          .then(function (r) {
            if (r.status === 401) {
              clearAuth();
              window.location.href = "/";
              return null;
            }
            return r.ok ? r.json() : null;
          })
          .then(function (data) {
            if (data && data.user) {
              saveAuth(token, data.user, Boolean(localStorage.getItem(TOKEN_KEY)));
            }
          })
          .catch(function () {});
      }
      return cachedUser;
    }

    try {
      const res = await apiFetch("/api/auth/me", { skipAuthRedirect: true });
      if (!res.ok) {
        clearAuth();
        window.location.href = "/";
        return null;
      }
      const data = await res.json();
      const remember = Boolean(localStorage.getItem(TOKEN_KEY));
      saveAuth(token, data.user, remember);
      if (allowedRoles && allowedRoles.length && allowedRoles.indexOf(data.user.role) === -1) {
        window.location.href = "/dashboard";
        return null;
      }
      return data.user;
    } catch (err) {
      return getUser();
    }
  }

  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function safeJson(res) {
    try {
      return await res.json();
    } catch (e) {
      return {};
    }
  }

  function ensureToastStack() {
    let stack = document.getElementById("vsfToastStack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "vsfToastStack";
      stack.className = "toast-stack";
      stack.setAttribute("aria-live", "polite");
      stack.setAttribute("aria-atomic", "false");
      document.body.appendChild(stack);
    }
    return stack;
  }

  function showToast(message, type, durationMs) {
    if (!message) return;
    const stack = ensureToastStack();
    const toast = document.createElement("div");
    const kind = type === "success" ? "toast-success" : type === "info" ? "toast-info" : "toast-error";
    toast.className = "toast " + kind;
    toast.setAttribute("role", "status");

    const msgSpan = document.createElement("span");
    msgSpan.textContent = message;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.innerHTML = "&times;";

    function dismiss() {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }
    closeBtn.addEventListener("click", dismiss);

    toast.appendChild(msgSpan);
    toast.appendChild(closeBtn);
    stack.appendChild(toast);

    while (stack.children.length > 4) {
      stack.removeChild(stack.firstChild);
    }

    const ms = durationMs == null ? (type === "error" ? 6000 : 4200) : durationMs;
    if (ms > 0) setTimeout(dismiss, ms);
  }

  function showAlert(id, message, type, opts) {
    const el = document.getElementById(id);
    if (el) {
      el.innerHTML = '<span>' + escapeHtml(message) + '</span>' +
        '<button type="button" class="alert-close" aria-label="Dismiss message">&times;</button>';
      el.className = "alert show " + (type === "success" ? "alert-success" : type === "info" ? "alert-info" : "alert-error");
      const closeBtn = el.querySelector(".alert-close");
      if (closeBtn) {
        closeBtn.addEventListener("click", function () { hideAlert(id); });
      }
    }
    if (!opts || opts.toast !== false) {
      showToast(message, type);
    }
  }

  function hideAlert(id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = "";
    el.className = "alert";
  }

  function setBusy(btn, busy) {
    if (!btn) return;
    if (busy) {
      btn.disabled = true;
      btn.classList.add("is-loading");
    } else {
      btn.disabled = false;
      btn.classList.remove("is-loading");
    }
  }

  async function withBusy(btn, _busyLabel, fn) {
    setBusy(btn, true);
    try {
      return await fn();
    } finally {
      setBusy(btn, false);
    }
  }

  const NAV_ICONS = {
    "/dashboard": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>',
    "/students": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "/case-history": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>',
    "/assessments": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>',
    "/therapy": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>',
    "/notifications": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>',
    "/feedback": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
    "/admin-management": '<svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>'
  };

  async function refreshReminderBadge() {
    try {
      const r = await apiFetch("/api/reminders/summary", { skipAuthRedirect: true });
      if (!r.ok) return;
      const data = await r.json();
      sessionStorage.setItem(REM_DUE_KEY, String(data.due_count || 0));
      sessionStorage.setItem(REM_TS_KEY, String(Date.now()));
      const badge = document.getElementById("navReminderBadge");
      if (badge) {
        if (data.due_count > 0) {
          badge.textContent = data.due_count;
          badge.style.display = "inline-block";
        } else {
          badge.style.display = "none";
        }
      }
    } catch (e) {}
  }

  function buildShell(activePath, user) {
    const navEl = document.getElementById("sidebarNav");
    const userNameEl = document.getElementById("topbarUserName");
    const userRoleEl = document.getElementById("topbarUserRole");
    if (userNameEl && user) userNameEl.textContent = user.name || user.email;
    if (userRoleEl && user) userRoleEl.textContent = user.role;

    if (!navEl || !user) return;
    const role = user.role;
    const links = [
      { href: "/dashboard", label: "Dashboard", roles: ["admin", "teacher", "parent"] },
      { href: "/students", label: role === "parent" ? "My Child" : "Students", roles: ["admin", "teacher", "parent"] },
      { href: "/case-history", label: "Diagnostic Report", roles: ["admin", "teacher"] },
      { href: "/assessments", label: "Assessments & Progress", roles: ["admin", "teacher"] },
      { href: "/therapy", label: "Therapy Modules", roles: ["admin", "teacher"] },
      { divider: true },
      { href: "/notifications", label: "Reminders", badgeId: "navReminderBadge", roles: ["admin", "teacher", "parent"] },
      { href: "/feedback", label: "Feedback & Communication", roles: ["admin", "teacher", "parent"] }
    ];

    if (role === "admin") {
      links.push({ divider: true });
      links.push({ href: "/admin-management", label: "Admin Management", roles: ["admin"] });
    }

    navEl.innerHTML = "";
    links.forEach(function (item) {
      if (item.divider) {
        const div = document.createElement("div");
        div.className = "nav-divider";
        div.setAttribute("aria-hidden", "true");
        navEl.appendChild(div);
        return;
      }
      if (item.roles.indexOf(role) === -1) return;
      const a = document.createElement("a");
      a.href = item.href;
      const isActive = activePath === item.href;
      a.className = "sidebar-link" + (isActive ? " active" : "");
      if (isActive) a.setAttribute("aria-current", "page");

      const inner = document.createElement("span");
      inner.className = "nav-link-inner";
      inner.innerHTML = (NAV_ICONS[item.href] || "") + "<span>" + escapeHtml(item.label) + "</span>";
      a.appendChild(inner);

      if (item.badgeId) {
        const badge = document.createElement("span");
        badge.className = "nav-badge";
        badge.id = item.badgeId;
        badge.style.display = "none";
        a.appendChild(badge);
      }
      navEl.appendChild(a);
    });

    // Render cached due reminders badge immediately, refresh only if stale (>45s)
    const badgeEl = document.getElementById("navReminderBadge");
    const cachedDue = Number(sessionStorage.getItem(REM_DUE_KEY) || 0);
    const remTs = Number(sessionStorage.getItem(REM_TS_KEY) || 0);
    if (badgeEl && cachedDue > 0) {
      badgeEl.textContent = cachedDue;
      badgeEl.style.display = "inline-block";
    }
    if (Date.now() - remTs > 45000 || activePath === "/notifications") {
      refreshReminderBadge();
    }
  }

  function wireShellControls() {
    const menuBtn = document.getElementById("mobileMenuBtn");
    const sidebar = document.getElementById("appSidebar");
    const overlay = document.getElementById("sidebarOverlay");

    function closeSidebar() {
      if (sidebar) sidebar.classList.remove("open");
      if (overlay) overlay.classList.remove("open");
      if (menuBtn) menuBtn.setAttribute("aria-expanded", "false");
    }

    if (menuBtn && sidebar && overlay) {
      menuBtn.addEventListener("click", function () {
        const isOpen = sidebar.classList.toggle("open");
        overlay.classList.toggle("open", isOpen);
        menuBtn.setAttribute("aria-expanded", String(isOpen));
      });
      overlay.addEventListener("click", closeSidebar);
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && sidebar.classList.contains("open")) {
          closeSidebar();
        }
      });
    }

    const backTop = document.getElementById("backToTopBtn");
    if (backTop) {
      window.addEventListener("scroll", function () {
        backTop.classList.toggle("visible", window.scrollY > 360);
      }, { passive: true });
      backTop.addEventListener("click", function () {
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async function () {
        setBusy(logoutBtn, true, "Logging out...");
        try {
          await apiFetch("/api/auth/logout", { method: "POST", skipAuthRedirect: true });
        } catch (e) {}
        clearAuth();
        window.location.href = "/";
      });
    }
  }

  function wirePasswordToggles(root) {
    (root || document).querySelectorAll("[data-eye]").forEach(function (btn) {
      if (btn.dataset.eyeWired) return;
      btn.dataset.eyeWired = "1";
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("click", function () {
        const inp = document.getElementById(btn.getAttribute("data-eye"));
        if (!inp) return;
        const showing = inp.type === "password";
        inp.type = showing ? "text" : "password";
        btn.textContent = showing ? "Hide" : "Show";
        btn.setAttribute("aria-pressed", String(showing));
      });
    });
  }

  function wireSearchClear(inputEl, onChange) {
    if (!inputEl) return;
    let wrap = inputEl.parentElement;
    if (!wrap || !wrap.classList.contains("search-wrap")) {
      wrap = document.createElement("div");
      wrap.className = "search-wrap";
      if (inputEl.style.maxWidth) {
        wrap.style.maxWidth = inputEl.style.maxWidth;
        inputEl.style.maxWidth = "none";
      }
      if (inputEl.style.width && inputEl.style.width !== "100%") {
        wrap.style.width = inputEl.style.width;
        wrap.style.minWidth = "160px";
        inputEl.style.width = "100%";
      }
      inputEl.parentNode.insertBefore(wrap, inputEl);
      wrap.appendChild(inputEl);
    }
    let btn = wrap.querySelector(".search-clear");
    if (!btn) {
      btn = document.createElement("button");
      btn.type = "button";
      btn.className = "search-clear";
      btn.setAttribute("aria-label", "Clear search");
      btn.innerHTML = "&times;";
      wrap.appendChild(btn);
    }
    function sync() {
      btn.classList.toggle("visible", Boolean(inputEl.value));
    }
    inputEl.addEventListener("input", sync);
    btn.addEventListener("click", function () {
      inputEl.value = "";
      sync();
      inputEl.focus();
      if (typeof onChange === "function") onChange();
      else inputEl.dispatchEvent(new Event("input"));
    });
    sync();
  }

  function trackDirty(container) {
    let dirty = false;
    if (container) {
      container.addEventListener("input", function (e) {
        if (e.isTrusted) dirty = true;
      });
      container.addEventListener("change", function (e) {
        if (e.isTrusted) dirty = true;
      });
    }
    window.addEventListener("beforeunload", function (e) {
      if (!dirty) return;
      e.preventDefault();
      e.returnValue = "";
    });
    return {
      isDirty: function () { return dirty; },
      markClean: function () { dirty = false; },
      confirmDiscard: function (msg) {
        if (!dirty) return true;
        return window.confirm(msg || "You have unsaved changes. Discard them and continue?");
      }
    };
  }

  async function downloadPdf(studentId, inline) {
    const url = "/api/students/" + studentId + "/pdf" + (inline ? "?inline=1" : "");
    const res = await apiFetch(url);
    if (!res.ok) {
      let msg = "Unable to generate PDF.";
      try {
        const err = await res.json();
        msg = err.message || err.error || msg;
      } catch (e) {}
      throw new Error(msg);
    }
    const blob = await res.blob();
    let filename = "Vikasam_Student_Report_" + studentId + ".pdf";
    const disp = res.headers.get("Content-Disposition") || "";
    const m = disp.match(/filename="?([^"]+)"?/i);
    if (m && m[1]) filename = m[1];
    return { blob: blob, filename: filename };
  }

  function triggerDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
  }

  global.VSFApp = {
    getToken: getToken,
    getUser: getUser,
    saveAuth: saveAuth,
    clearAuth: clearAuth,
    apiFetch: apiFetch,
    requireAuth: requireAuth,
    escapeHtml: escapeHtml,
    safeJson: safeJson,
    showToast: showToast,
    showAlert: showAlert,
    hideAlert: hideAlert,
    setBusy: setBusy,
    withBusy: withBusy,
    refreshReminderBadge: refreshReminderBadge,
    buildShell: buildShell,
    wireShellControls: wireShellControls,
    wirePasswordToggles: wirePasswordToggles,
    wireSearchClear: wireSearchClear,
    trackDirty: trackDirty,
    downloadPdf: downloadPdf,
    triggerDownload: triggerDownload
  };
})(window);
