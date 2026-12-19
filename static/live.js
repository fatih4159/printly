const search = document.querySelector('[type=search]');
const filters = document.querySelectorAll('[data-filter]');
let kind = 'all';
function filterOrders() {
  let count = 0;
  for (const row of document.querySelectorAll('.order')) {
    row.hidden = (kind !== 'all' && row.dataset.kind !== kind) ||
      !row.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
    if (!row.hidden) count++;
  }
  document.querySelector('#empty').hidden = count > 0;
}
search?.addEventListener('input', filterOrders);
filters.forEach(button => button.onclick = () => {
  kind = button.dataset.filter;
  filters.forEach(x => x.setAttribute('aria-pressed',String(x === button)));
  filterOrders();
});
for (const form of document.querySelectorAll('form[data-pages]')) {
  const update = () => {
    const pages = form.elements.copies.valueAsNumber * Number(form.dataset.pages);
    const cents = Number(form.dataset.first) + (pages-1)*Number(form.dataset.next);
    form.querySelector('output').textContent = !form.elements.copies.validity.valid ?
      '1 bis 20 Exemplare wählen' : pages+' Seiten · '+(pages>1 && !form.dataset.next ?
      'Folgepreis offen' : (cents/100).toLocaleString('de-DE',{style:'currency',currency:'EUR'}));
  };
  form.addEventListener('input',update);
  update();
}
if (!search || document.querySelector('[data-refresh]')) setInterval(() => {
  if (kind==='all' && !search?.value && !document.querySelector('input:focus, input[name=customer]:not(:placeholder-shown), input:checked:not([value=portrait]), details[open]')) location.reload();
},4000);
