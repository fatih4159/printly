setTimeout(() => {
  if (!document.querySelector('input:checked, input:focus, input[name=customer]:not(:placeholder-shown), details[open]') &&
      !Array.from(document.querySelectorAll('input[type=number]')).some(x => x.value !== '1')) {
    location.reload();
  }
}, 4000);
