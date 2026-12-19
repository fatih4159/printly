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
const money = cents => (cents/100).toLocaleString('de-DE',{style:'currency',currency:'EUR'});
const quotes = [...document.querySelectorAll('form[data-pages]')];
function updatePrice(form) {
  const count = form.elements.copies;
  const pages = count.valueAsNumber * Number(form.dataset.pages);
  const first = Number(form.dataset.first);
  const next = form.dataset.next;
  const missing = pages>1 && next==='';
  const total = money(first + (pages-1)*Number(next));
  const valid = count.validity.valid && Number.isInteger(pages);
  form.closest('.order').querySelector('summary strong').textContent =
    !valid || missing ? '–' : total;
  form.querySelector('output').textContent = valid ?
    pages+(pages===1?' Seite':' Seiten')+' · '+(missing?'Folgepreis offen':total) :
    '1 bis 20 Exemplare wählen';
  form.querySelector('[data-breakdown]').textContent = !valid ? '' :
    'Erste Seite '+money(first)+(pages>1 && !missing ?
      ' + '+(pages-1)+' × '+money(Number(next))+' für Folgeseiten' : '');
  form.elements.tariff.value = form.dataset.first + ':' + next;
}
for (const form of quotes) {
  form.addEventListener('input', () => updatePrice(form));
  updatePrice(form);
}
let checking = false;
async function syncRates() {
  if (checking || document.hidden) return;
  checking = true;
  try {
    const response = await fetch('/prices/current',{cache:'no-store'});
    if (!response.ok || response.redirected) return;
    const rates = await response.json();
    for (const form of quotes) {
      const first = String(rates.print_first);
      const next = String(rates.print_next ?? '');
      if (form.dataset.first !== first || form.dataset.next !== next) {
        form.dataset.first = first;
        form.dataset.next = next;
        form.elements.approve.checked = false;
        form.querySelector('[data-change]').hidden = false;
      }
      updatePrice(form);
    }
    for (const el of document.querySelectorAll('[data-scan-pages]')) {
      el.textContent = money(rates.scan_first+(Number(el.dataset.scanPages)-1)*rates.scan_next);
    }
    const hint = document.querySelector('[data-missing]');
    if (hint) hint.hidden = rates.print_next!==null;
  } catch {
    // The server also checks the tariff when approving a job.
  } finally { checking = false; }
}
if (quotes.length || document.querySelector('[data-scan-pages]')) {
  window.addEventListener('pageshow',syncRates);
  window.addEventListener('focus',syncRates);
  document.addEventListener('visibilitychange',syncRates);
  setInterval(syncRates,10000);
}
if (!search || document.querySelector('[data-refresh]')) setInterval(() => {
  if (kind==='all' && !search?.value && !document.querySelector('input:focus, input[name=customer]:not(:placeholder-shown), input:checked:not([value=portrait]), details[open]')) location.reload();
},4000);
