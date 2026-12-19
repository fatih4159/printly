setTimeout(() => {
  if (!document.querySelector('input:checked, input:focus, details[open]') &&
      !Array.from(document.querySelectorAll('input[type=number]')).some(x => x.value !== '1')) {
    location.reload();
  }
}, 4000);
