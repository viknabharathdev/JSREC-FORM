const picker = document.querySelector('#student-picker');
if (typeof picker.showModal === 'function') {
  picker.removeAttribute('open');
  picker.showModal();
  picker.addEventListener('cancel', event => {
    event.preventDefault();
    picker.querySelector('a').click();
  });
}

const selection = document.querySelector('#mentee-selection');
if (selection) {
  selection.addEventListener('change', () => {
    const count = selection.querySelectorAll('input:checked').length;
    document.querySelector('#selected-count').value = `${count} selected`;
  });
}
