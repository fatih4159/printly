const search = document.querySelector('[type=search]');
const filters = document.querySelectorAll('[data-filter]');
const typeFilter = document.querySelector('#type');
let kind = 'active';
function filterOrders() {
  let count=0;
  const query=search.value.trim().toLowerCase();
  for (const row of document.querySelectorAll('.order')) {
    const state=row.dataset.state;
    const match=kind==='active' ? !['completed','expired'].includes(state) : kind==='all'||state===kind;
    row.hidden=!match || (typeFilter.value && row.dataset.kind!==typeFilter.value) ||
      !row.textContent.toLowerCase().includes(query);
    if (!row.hidden) count++;
  }
  const empty=document.querySelector('#empty');
  empty.hidden=count>0;
  empty.querySelector('h2').textContent=query||typeFilter.value?'Keine Treffer':
    kind==='active'?'Keine offenen Aufträge':kind==='completed'?'Noch nichts abgeschlossen':'Keine Aufträge';
  empty.querySelector('p').textContent=query||typeFilter.value?'Ändere die Suche oder den Filter.':
    kind==='active'?'Starte oben einen Druck oder Scan.':'Hier findest du Aufträge der letzten 24 Stunden.';
}
if (search) {
  search.addEventListener('input',filterOrders);
  typeFilter.addEventListener('change',filterOrders);
  window.addEventListener('pageshow',filterOrders);
  filterOrders();
}
filters.forEach(button => button.onclick = () => {
  kind=button.dataset.filter;
  filters.forEach(x => x.setAttribute('aria-pressed',String(x===button)));
  filterOrders();
});
for (const button of document.querySelectorAll('[data-dialog]')) {
  button.onclick=()=>document.getElementById(button.dataset.dialog).showModal();
}
for (const button of document.querySelectorAll('[data-step]')) {
  button.onclick=()=>{
    const field=button.form.elements.copies;
    field.stepUp(Number(button.dataset.step));
    field.dispatchEvent(new Event('input',{bubbles:true}));
  };
}
const money = cents => (cents/100).toLocaleString('de-DE',{style:'currency',currency:'EUR'});
const quotes = [...document.querySelectorAll('form[data-pages]')];
function amount(pages,first,next) {
  if (!pages || first==null || (pages>1 && next==null)) return 'Preis offen';
  return money(first+(pages-1)*(next??0));
}
function renderBill(bill,pages,first,next) {
  bill.querySelector('[data-first-cost]').textContent=money(first);
  bill.querySelector('[data-extra]').hidden=pages<=1;
  bill.querySelector('[data-quantity]').textContent=next==null ? 'Preis offen' : (pages-1)+' × '+money(next);
  bill.querySelector('[data-extra-cost]').textContent=next==null ? '–' : money((pages-1)*next);
  bill.querySelector('[data-pages-label]').textContent=pages+(pages===1?' Seite':' Seiten');
  bill.querySelector('[data-total]').textContent=amount(pages,first,next);
}
function updatePrice(form) {
  const count=form.elements.copies;
  const pages=count.valueAsNumber*Number(form.dataset.pages);
  const bill=form.querySelector('.bill');
  if (count.validity.valid && Number.isInteger(pages)) {
    renderBill(bill,pages,Number(form.dataset.first),form.dataset.next===''?null:Number(form.dataset.next));
  } else {
    bill.querySelector('[data-extra]').hidden=true;
    bill.querySelector('[data-pages-label]').textContent='1 bis 20 Exemplare wählen';
    bill.querySelector('[data-total]').textContent='–';
  }
  form.elements.tariff.value=form.dataset.first+':'+form.dataset.next;
}
for (const example of document.querySelectorAll('[data-example]')) {
  const form=example.closest('form');
  const cents = suffix => {
    const value=form.elements[example.dataset.example+suffix].value.trim().replace(',','.');
    return /^[0-9]{1,4}(?:[.][0-9]{1,2})?$/.test(value) ? Math.round(Number(value)*100) : null;
  };
  const calculate=()=>example.querySelectorAll('[data-count]').forEach(cell=>{
    cell.textContent=amount(Number(cell.dataset.count),cents('_first'),cents('_next'));
  });
  form.addEventListener('input',calculate);
  calculate();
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
    for (const el of document.querySelectorAll('[data-live-units]')) {
      const type=el.closest('.order').dataset.kind;
      el.textContent=amount(Number(el.dataset.liveUnits),rates[type+'_first'],rates[type+'_next']);
    }
    const bill=document.querySelector('[data-scan-bill]');
    if (bill) {
      renderBill(bill,Number(bill.dataset.scanBill),rates.scan_first,rates.scan_next);
      const input=document.querySelector('[name=scan_rate]');
      const current=rates.scan_first+':'+rates.scan_next;
      if (input && input.value!==current) {
        input.form.elements.approve.checked=false;
        input.value=current;
      }
    }
    const hint = document.querySelector('[data-missing]');
    if (hint) hint.hidden = rates.print_next!==null;
  } catch {
    // The server also checks the tariff when approving a job.
  } finally { checking = false; }
}
if (quotes.length || document.querySelector('[data-live-units],[data-scan-bill]')) {
  window.addEventListener('pageshow',syncRates);
  window.addEventListener('focus',syncRates);
  document.addEventListener('visibilitychange',syncRates);
  setInterval(syncRates,10000);
}
if (document.querySelector('[data-refresh]') || !document.querySelector('nav')) setInterval(() => {
  if ((!search || (kind==='active' && !typeFilter.value && !search.value)) && !document.hidden && !document.querySelector('dialog[open], input:focus, select:focus, input[name=customer]:not(:placeholder-shown), input:checked:not([value=portrait]), details[open]')) location.reload();
},4000);


const parts = [...document.querySelectorAll('select[name=bundle]')];
if (parts.length) {
  function summarize(reset=true) {
    const files = {};
    parts.forEach((select,index) => (files[select.value] ??= []).push(index+1));
    document.querySelector('.plan').textContent = Object.entries(files)
      .map(([n,pages]) => 'PDF '+n+' · Seiten '+pages.join(', ')).join('\n');
    if (reset) parts[0].form.elements.approve.checked=false;
  }
  for (const select of parts) select.onchange=()=>summarize();
  for (const button of document.querySelectorAll('[data-mode]')) button.onclick=()=>{
    parts.forEach((select,i)=>select.value=button.dataset.mode==='split'?i+1:1);
    summarize();
  };
  summarize(false);
}
