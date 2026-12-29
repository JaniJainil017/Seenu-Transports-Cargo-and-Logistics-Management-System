// Keep small client-side helpers here; Django remains responsible for validation.
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('input, textarea, select').forEach((field) => {
    if (!field.classList.contains('form-control') && !field.classList.contains('form-select')) {
      field.classList.add(field.tagName === 'SELECT' ? 'form-select' : 'form-control');
    }
  });
});
