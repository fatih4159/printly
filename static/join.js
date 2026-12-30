const form = document.querySelector('form[action="/join"]');
const result = document.querySelector('#result');
function openOrder(hash) {
  const match = /^#order=([a-f0-9]{40}|[a-f0-9]{48})$/.exec(hash);
  if (!match) throw Error();
  form.elements.code.value = match[1];
  form.submit();
}
if (location.hash.startsWith('#order=')) {
  const hash = location.hash;
  history.replaceState(null,'','/');
  try { openOrder(hash); } catch { result.textContent='Ungültiger Auftragscode.'; }
}
document.querySelector('#photo').onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  event.target.value = '';
  result.textContent = 'Code wird gelesen …';
  try {
    const bitmap = await createImageBitmap(file);
    const canvas = document.createElement('canvas');
    const scale = Math.min(1,1600/Math.max(bitmap.width,bitmap.height));
    canvas.width = bitmap.width*scale;
    canvas.height = bitmap.height*scale;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    bitmap.close();
    const data = ctx.getImageData(0,0,canvas.width,canvas.height);
    const qr = jsQR(data.data,data.width,data.height,{inversionAttempts:'dontInvert'});
    const url = new URL(qr.data);
    if (!['http://printly.local','https://printly.cynefa.com'].includes(url.origin)) throw Error();
    openOrder(url.hash);
  } catch {
    result.textContent = 'Auftragscode nicht erkannt. Bitte näher fotografieren.';
  }
};
