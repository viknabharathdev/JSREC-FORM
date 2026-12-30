const toggle = document.querySelector('[data-password-toggle]');
if (toggle) {
  const password = document.getElementById(toggle.getAttribute('aria-controls'));
  toggle.hidden = false;
  toggle.addEventListener('click', () => {
    const show = password.type === 'password';
    password.type = show ? 'text' : 'password';
    toggle.textContent = show ? 'Hide password' : 'Show password';
  });
}

const trigger = document.querySelector("[data-portal-menu]");
const drawer = trigger && document.getElementById(trigger.getAttribute("aria-controls"));
if (trigger && drawer) {
  trigger.addEventListener('click', () => {
    drawer.showModal();
    trigger.setAttribute('aria-expanded', 'true');
  });
  drawer.addEventListener('close', () => {
    trigger.setAttribute('aria-expanded', 'false');
  });
  drawer.addEventListener('click', event => {
    if (event.target === drawer) drawer.close();
  });
}

const livePage = document.querySelector('[data-poll-seconds]');
const liveRegions = livePage && Array.from(livePage.querySelectorAll('[data-live]'));
if (liveRegions?.length) {
  const announcement = livePage.querySelector('[data-live-announcement]');
  const interval = Number(livePage.dataset.pollSeconds) * 1000;
  const summaryUrl = liveRegions.length === 1 && liveRegions[0].dataset.summaryUrl;
  let stopped = false;
  let request = null;
  let timer;
  let updateCount = 0;
  let failures = 0;
  const editedForms = new Set();

  livePage.addEventListener('input', event => {
    const form = event.target.closest('form');
    if (form?.method === 'post') editedForms.add(form);
  });
  livePage.addEventListener('reset', event => editedForms.delete(event.target));

  function editing() {
    return editedForms.size > 0 || document.querySelector('dialog[open], .modal.show') ||
      document.activeElement?.matches('input, textarea, select, [contenteditable]');
  }

  function temporaryFailure() {
    failures += 1;
    if (failures === 2) notify('Live updates are temporarily unavailable. Retrying automatically.');
  }

  function notify(message) {
    announcement.classList.replace('visually-hidden', 'notice');
    announcement.textContent = message;
  }

  function schedule(delay = interval) {
    clearTimeout(timer);
    if (!document.hidden && !stopped) timer = setTimeout(refresh, delay);
  }

  async function refresh() {
    if (document.hidden || stopped || request) return;
    if (editing()) {
      schedule();
      return;
    }
    request = new AbortController();
    try {
      const response = await fetch(summaryUrl || location.href, { cache: 'no-store', signal: request.signal });
      if (response.redirected || response.status === 401 || response.status === 403 || response.status === 404) {
        stopped = true;
        notify('Reload this page to continue receiving updates.');
        return;
      }
      if (!response.ok) {
        temporaryFailure();
        return;
      }
      const summary = summaryUrl ? await response.json() : null;
      const next = summary ? null : new DOMParser().parseFromString(await response.text(), 'text/html');
      const account = summary ? String(summary.account) : next.querySelector('[data-poll-account]')?.dataset.pollAccount;
      if (account !== livePage.dataset.pollAccount) {
        stopped = true;
        notify('Your sign-in changed. Reload this page to continue.');
        return;
      }
      if (document.hidden || editing()) return;
      let updated = false;
      if (summary) {
        const count = liveRegions[0].querySelector('[data-unread]');
        updated = String(summary.unread) !== count.textContent;
        count.textContent = summary.unread;
        count.setAttribute('aria-label', `${summary.unread} unread`);
        count.hidden = !summary.unread;
      } else {
        for (const region of liveRegions) {
          if (region.contains(document.activeElement)) continue;
          const incoming = next.querySelector(`[data-live="${region.dataset.live}"]`);
          if (incoming && incoming.innerHTML !== region.innerHTML) {
            region.replaceChildren(...incoming.childNodes);
            updated = true;
          }
        }
      }
      if (updated) {
        updateCount += 1;
        notify(updateCount === 1 ? 'Academic records updated.' : `Academic records updated (${updateCount}).`);
      } else if (failures >= 2) {
        notify('Live updates resumed.');
      }
      failures = 0;
    } catch (error) {
      if (error.name !== 'AbortError') temporaryFailure();
    } finally {
      request = null;
      schedule();
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      clearTimeout(timer);
      request?.abort();
    } else {
      schedule(0);
    }
  });
  schedule();
}

const passwordFeedback = document.querySelector('[data-password-strength]');
if (passwordFeedback) {
  const field = document.querySelector('[name="password"]');
  field.addEventListener('input', () => {
    const value = field.value;
    passwordFeedback.textContent = value.length < 12
      ? `Use at least 12 characters. ${12 - value.length} more needed.`
      : (value.length >= 18 ? 'Long passphrase. Keep it unique to this account.' : 'Minimum length met. A longer passphrase is harder to guess.');
  });
}

const sidebarToggle = document.querySelector('[data-sidebar-toggle]');
if (sidebarToggle) {
  const shell = sidebarToggle.closest('.portal-shell');
  const updateSidebar = collapsed => {
    shell.toggleAttribute('data-sidebar-collapsed', collapsed);
    sidebarToggle.setAttribute('aria-expanded', String(!collapsed));
    sidebarToggle.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
  };
  try { updateSidebar(localStorage.getItem('jsrec-sidebar') === 'collapsed'); } catch {}
  sidebarToggle.addEventListener('click', () => {
    const collapsed = !shell.hasAttribute('data-sidebar-collapsed');
    updateSidebar(collapsed);
    try { localStorage.setItem('jsrec-sidebar', collapsed ? 'collapsed' : 'expanded'); } catch {}
  });
}

document.addEventListener('submit', event => {
  const prompt = event.target.dataset.confirmText;
  if (prompt && !window.confirm(prompt)) event.preventDefault();
});

const academicYear = document.querySelector('[data-academic-year]');
if (academicYear) {
  const help = document.querySelector('[data-year-range]');
  academicYear.addEventListener('change', () => {
    help.textContent = academicYear.selectedOptions[0]?.dataset.range || 'Select an academic year to see the permitted dates.';
  });
}

// Preserve native validation and connect its message to the affected control.
document.addEventListener('invalid', event => {
  const control = event.target;
  if (!control.matches('input:not([type=radio]), select, textarea') || !control.form || !control.labels?.length) return;
  if (control.dataset.clientError) return;
  const identifier = `client-error-${Array.from(document.forms).indexOf(control.form)}-${Array.from(control.form.elements).indexOf(control)}`;
  const message = document.createElement('p');
  message.id = identifier;
  message.className = 'field-error';
  message.textContent = control.validationMessage;
  const label = control.closest('label');
  const target = label || control.closest('.password-field') || control;
  target.after(message);
  control.dataset.clientError = identifier;
  const original = control.getAttribute('aria-describedby');
  const invalid = control.getAttribute('aria-invalid');
  control.setAttribute('aria-describedby', [original, identifier].filter(Boolean).join(' '));
  control.setAttribute('aria-invalid', 'true');
  const clearMessage = () => {
    if (!control.validity.valid) {
      message.textContent = control.validationMessage;
      return;
    }
    message.remove();
    delete control.dataset.clientError;
    if (original) control.setAttribute('aria-describedby', original);
    else control.removeAttribute('aria-describedby');
    if (invalid) control.setAttribute('aria-invalid', invalid);
    else control.removeAttribute('aria-invalid');
    control.removeEventListener('input', clearMessage);
    control.removeEventListener('change', clearMessage);
  };
  control.addEventListener('input', clearMessage);
  control.addEventListener('change', clearMessage);
}, true);
