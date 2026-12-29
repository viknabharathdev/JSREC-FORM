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
  let stopped = false;
  let request = null;
  let timer;
  let updateCount = 0;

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
    request = new AbortController();
    try {
      const response = await fetch(location.href, { cache: 'no-store', signal: request.signal });
      if (response.redirected || response.status === 401 || response.status === 403 || response.status === 404) {
        stopped = true;
        notify('Reload this page to continue receiving updates.');
        return;
      }
      if (!response.ok) return;
      const next = new DOMParser().parseFromString(await response.text(), 'text/html');
      if (next.querySelector('[data-poll-account]')?.dataset.pollAccount !== livePage.dataset.pollAccount) {
        stopped = true;
        notify('Your sign-in changed. Reload this page to continue.');
        return;
      }
      if (document.hidden) return;
      let updated = false;
      for (const region of liveRegions) {
        if (region.contains(document.activeElement)) continue;
        const incoming = next.querySelector(`[data-live="${region.dataset.live}"]`);
        if (incoming && incoming.innerHTML !== region.innerHTML) {
          region.replaceChildren(...incoming.childNodes);
          updated = true;
        }
      }
      if (updated) {
        updateCount += 1;
        notify(updateCount === 1 ? 'Academic records updated.' : `Academic records updated (${updateCount}).`);
      }
    } catch {
      // A transient network failure will be retried on the next visible interval.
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
