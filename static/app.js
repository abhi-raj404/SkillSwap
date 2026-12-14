document.addEventListener("DOMContentLoaded", () => {
  // 1. Dark Mode Toggle
  const themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      const nextTheme = isDark ? "light" : "dark";
      if (nextTheme === "dark") {
        document.documentElement.setAttribute("data-theme", "dark");
      } else {
        document.documentElement.removeAttribute("data-theme");
      }
      try {
        localStorage.setItem("skillswap-theme", nextTheme);
      } catch (e) {}
    });
  }

  // 2. Member Switcher (CSP-safe listener, no inline onchange)
  const memberSelect = document.getElementById("member-select");
  if (memberSelect) {
    memberSelect.addEventListener("change", () => {
      const form = memberSelect.closest("form");
      if (form) form.submit();
    });
  }

  // 3. Dismissible Flash Banners
  document.querySelectorAll(".flash-close").forEach((btn) => {
    btn.addEventListener("click", () => {
      const flash = btn.closest(".flash");
      if (flash) flash.remove();
    });
  });

  // 4. Auto-submit Marketplace Filter Selects
  document.querySelectorAll("[data-auto-submit='true']").forEach((select) => {
    select.addEventListener("change", () => {
      const form = select.closest("form");
      if (form) form.submit();
    });
  });

  // 5. Custom Accessible Confirmation Modal
  const dialog = document.getElementById("confirm-dialog");
  const msgEl = document.getElementById("confirm-dialog-message");
  const okBtn = document.getElementById("confirm-dialog-ok");
  const cancelBtn = document.getElementById("confirm-dialog-cancel");
  let pendingForm = null;
  let pendingTrigger = null;

  if (dialog && typeof dialog.showModal === "function") {
    document.querySelectorAll("[data-confirm]").forEach((btn) => {
      btn.addEventListener("click", (event) => {
        const msg = btn.getAttribute("data-confirm");
        const form = btn.closest("form");
        if (!msg || !form) return;
        event.preventDefault();
        pendingForm = form;
        pendingTrigger = btn;
        msgEl.textContent = msg;
        okBtn.className = btn.classList.contains("btn-danger")
          ? "btn btn-danger"
          : "btn btn-primary";
        dialog.showModal();
      });
    });

    cancelBtn.addEventListener("click", () => {
      pendingForm = null;
      pendingTrigger = null;
      dialog.close();
    });

    okBtn.addEventListener("click", () => {
      const formToSubmit = pendingForm;
      const trigger = pendingTrigger;
      pendingForm = null;
      pendingTrigger = null;
      dialog.close();
      if (formToSubmit) {
        if (trigger && trigger.name) {
          const hidden = document.createElement("input");
          hidden.type = "hidden";
          hidden.name = trigger.name;
          hidden.value = trigger.value;
          formToSubmit.appendChild(hidden);
        }
        if (trigger) {
          trigger.disabled = true;
        }
        formToSubmit.submit();
      }
    });

    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) {
        pendingForm = null;
        pendingTrigger = null;
        dialog.close();
      }
    });
  } else {
    document.querySelectorAll("[data-confirm]").forEach((btn) => {
      btn.addEventListener("click", (event) => {
        const msg = btn.getAttribute("data-confirm");
        if (msg && !window.confirm(msg)) {
          event.preventDefault();
        }
      });
    });
  }

  // 6. Prevent accidental double-submits on non-confirm POST forms
  document.querySelectorAll("form[method='post']").forEach((form) => {
    form.addEventListener("submit", () => {
      form.querySelectorAll("button[type='submit']:not([data-confirm])").forEach((btn) => {
        btn.disabled = true;
      });
    });
  });

  // 7. Dynamic Slot Rows & Local Bounds on Mentor Desk
  function toLocalInputStr(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return (
      date.getFullYear() +
      "-" +
      pad(date.getMonth() + 1) +
      "-" +
      pad(date.getDate()) +
      "T" +
      pad(date.getHours()) +
      ":" +
      pad(date.getMinutes())
    );
  }

  function applySlotBounds(input) {
    const now = new Date();
    const max = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000);
    input.min = toLocalInputStr(now);
    input.max = toLocalInputStr(max);
  }

  document.querySelectorAll("input[type='datetime-local'][name='slots']").forEach(applySlotBounds);

  const addSlotBtn = document.getElementById("add-slot-btn");
  const slotContainer = document.getElementById("slot-inputs");
  if (addSlotBtn && slotContainer) {
    addSlotBtn.addEventListener("click", () => {
      const idx = slotContainer.querySelectorAll("input[name='slots']").length;
      const row = document.createElement("div");
      row.className = "slot-input-row";

      const input = document.createElement("input");
      input.type = "datetime-local";
      input.name = "slots";
      input.id = `slot-${idx}`;
      applySlotBounds(input);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "btn btn-ghost btn-sm";
      removeBtn.textContent = "Remove";
      removeBtn.addEventListener("click", () => row.remove());

      row.appendChild(input);
      row.appendChild(removeBtn);
      slotContainer.appendChild(row);
    });
  }
});
