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

  function showAlert(id, message, type) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = message;
    el.className = "alert show " + (type === "success" ? "alert-success" : type === "info" ? "alert-info" : "alert-error");
  }

  function hideAlert(id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = "";
    el.className = "alert";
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
      a.className = "sidebar-link" + (activePath === item.href ? " active" : "");
      a.textContent = item.label;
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
      apiFetch("/api/reminders/summary", { skipAuthRedirect: true })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data) return;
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
        })
        .catch(function () {});
    }
  }

  function wireShellControls() {
    const menuBtn = document.getElementById("mobileMenuBtn");
    const sidebar = document.getElementById("appSidebar");
    const overlay = document.getElementById("sidebarOverlay");
    if (menuBtn && sidebar && overlay) {
      menuBtn.addEventListener("click", function () {
        sidebar.classList.toggle("open");
        overlay.classList.toggle("open");
      });
      overlay.addEventListener("click", function () {
        sidebar.classList.remove("open");
        overlay.classList.remove("open");
      });
    }

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async function () {
        try {
          await apiFetch("/api/auth/logout", { method: "POST", skipAuthRedirect: true });
        } catch (e) {}
        clearAuth();
        window.location.href = "/";
      });
    }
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
    showAlert: showAlert,
    hideAlert: hideAlert,
    buildShell: buildShell,
    wireShellControls: wireShellControls,
    downloadPdf: downloadPdf,
    triggerDownload: triggerDownload
  };
})(window);
