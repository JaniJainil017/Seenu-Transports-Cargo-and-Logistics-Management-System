// Small client-side UI helpers; Django remains responsible for all validation.
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('input, textarea, select').forEach((field) => {
    const type = (field.getAttribute('type') || '').toLowerCase();
    if (['checkbox', 'radio', 'hidden', 'submit', 'button', 'reset', 'file'].includes(type)) {
      if (type === 'file' && !field.classList.contains('form-control')) {
        field.classList.add('form-control');
      }
      return;
    }
    if (!field.classList.contains('form-control') && !field.classList.contains('form-select')) {
      field.classList.add(field.tagName === 'SELECT' ? 'form-select' : 'form-control');
    }
  });

  // Subtle loading indicator on form submits marked with data-loading
  document.querySelectorAll('form[data-loading]').forEach((form) => {
    form.addEventListener('submit', () => {
      const btn = form.querySelector('button[type="submit"], button:not([type])');
      if (btn && !btn.disabled) {
        btn.disabled = true;
        btn.dataset.originalText = btn.innerHTML;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Please wait…';
      }
    });
  });
});
