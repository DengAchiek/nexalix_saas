/* Nexalix shared interface behaviour. Vanilla JavaScript only. */
(function () {
  "use strict";

  // Mobile sidebar toggle for the application shell.
  var sidebar = document.querySelector("[data-nx-sidebar]");
  var backdrop = document.querySelector("[data-nx-backdrop]");
  var toggles = document.querySelectorAll("[data-nx-sidebar-toggle]");

  function setSidebar(open) {
    if (!sidebar) return;
    sidebar.classList.toggle("is-open", open);
    if (backdrop) backdrop.classList.toggle("is-open", open);
    toggles.forEach(function (button) {
      button.setAttribute("aria-expanded", String(open));
    });
  }

  toggles.forEach(function (button) {
    button.addEventListener("click", function () {
      setSidebar(!sidebar.classList.contains("is-open"));
    });
  });
  if (backdrop) backdrop.addEventListener("click", function () { setSidebar(false); });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") setSidebar(false);
  });

  // Desktop navigation can collapse without removing permission-aware labels
  // from the document's accessible navigation tree.
  var appShell = document.querySelector(".nx-app");
  var collapseToggles = document.querySelectorAll("[data-nx-collapse-toggle]");
  function setCollapsed(collapsed) {
    if (!appShell) return;
    appShell.classList.toggle("is-sidebar-collapsed", collapsed);
    collapseToggles.forEach(function (button) {
      button.setAttribute("aria-expanded", String(!collapsed));
      button.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
      button.setAttribute("title", collapsed ? "Expand sidebar" : "Collapse sidebar");
    });
    try { window.localStorage.setItem("nexalix-sidebar-collapsed", String(collapsed)); } catch (error) { /* storage may be disabled */ }
  }
  if (appShell && window.matchMedia("(min-width: 992px)").matches) {
    try { setCollapsed(window.localStorage.getItem("nexalix-sidebar-collapsed") === "true"); } catch (error) { /* storage may be disabled */ }
  }
  collapseToggles.forEach(function (button) {
    button.addEventListener("click", function () {
      setCollapsed(!appShell.classList.contains("is-sidebar-collapsed"));
    });
  });

  // The visible search shortcut is available on both Mac and PC keyboards.
  document.addEventListener("keydown", function (event) {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      var search = document.querySelector("[data-nx-global-search]");
      if (!search) return;
      event.preventDefault();
      search.focus();
      search.select();
    }
  });
  if (sidebar) {
    sidebar.querySelectorAll("a.nx-sidebar-link").forEach(function (link) {
      link.addEventListener("click", function () { setSidebar(false); });
    });
  }

  // Confirmation dialog for destructive actions.
  // Usage: <form method="post" data-confirm="Delete this invoice?">
  // Requires templates/components/_confirm_modal.html on the page.
  var modalElement = document.getElementById("nxConfirmModal");
  var pendingForm = null;

  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute("data-confirm");
    if (!message || form.dataset.confirmed === "true") return;
    event.preventDefault();
    if (!modalElement || !window.bootstrap) {
      if (window.confirm(message)) { form.dataset.confirmed = "true"; form.submit(); }
      return;
    }
    pendingForm = form;
    modalElement.querySelector("[data-nx-confirm-message]").textContent = message;
    window.bootstrap.Modal.getOrCreateInstance(modalElement).show();
  });

  if (modalElement) {
    modalElement.querySelector("[data-nx-confirm-accept]").addEventListener("click", function () {
      if (!pendingForm) return;
      pendingForm.dataset.confirmed = "true";
      pendingForm.submit();
    });
    modalElement.addEventListener("hidden.bs.modal", function () { pendingForm = null; });
  }
})();
