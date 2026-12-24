const failedDialog = document.querySelector('[data-reopen]');
if (failedDialog && window.bootstrap) {
  bootstrap.Modal.getOrCreateInstance(failedDialog).show(
    document.querySelector(`[data-bs-target="#${failedDialog.id}"]`)
  );
}

for (const form of document.querySelectorAll('.modal-form')) {
  form.addEventListener('submit', () => {
    form.querySelector('[type="submit"]').disabled = true;
  });
}
