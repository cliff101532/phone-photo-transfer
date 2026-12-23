const $ = id => document.getElementById(id);
const isDesktop = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
const fragment = new URLSearchParams(location.hash.slice(1));
let token = fragment.get('token') || sessionStorage.getItem('photo-token') || '';
if (fragment.has('token')) {
  sessionStorage.setItem('photo-token', token);
  history.replaceState(null, '', location.pathname);
}
let connections = [], photoSignature = '', blobUrls = [], working = false, refreshing = false;
const pending = [];
const auth = () => ({Authorization: `Bearer ${token}`});
const mb = n => n < 1024 * 1024 ? `${Math.round(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
function notice(message) { $('notice').textContent = message; $('notice').hidden = !message; }
function online(ok) { $('connection').textContent = ok ? '電腦已連線' : '連線中斷'; $('connection').classList.toggle('offline', !ok); }
async function api(path) {
  const r = await fetch(path, {headers: auth(), cache: 'no-store'});
  if (!r.ok) { const e = await r.json().catch(() => ({})); throw Error(e.detail || `連線錯誤 ${r.status}`); }
  return r;
}
async function refresh() {
  if (!token || refreshing) return;
  refreshing = true;
  try {
    const data = await (await api('/api/photos')).json();
    online(true);
    const signature = JSON.stringify(data.items.map(x => x.id));
    $('count').textContent = data.count;
    $('empty').hidden = data.items.length > 0;
    if (signature === photoSignature) return;
    const nextUrls = [], cards = document.createDocumentFragment();
    for (const item of data.items) {
      const card = document.createElement('article'); card.className = 'photo';
      const img = document.createElement('img'); img.alt = item.name;
      try {
        const blob = await (await api(`/api/photos/${item.id}/thumbnail`)).blob();
        img.src = URL.createObjectURL(blob); nextUrls.push(img.src);
      } catch { img.alt = '預覽暫時無法載入'; }
      const info = document.createElement('div'); info.className = 'photo-info';
      const name = document.createElement('div'); name.className = 'photo-name'; name.textContent = item.name; name.title = item.name;
      const meta = document.createElement('div'); meta.className = 'photo-meta'; meta.textContent = `${mb(item.bytes)} · ${(item.media_type || '').startsWith('video/') ? '影片' : item.width + ' × ' + item.height}`;
      info.append(name, meta); card.append(img, info); cards.append(card);
    }
    $('gallery').replaceChildren(cards); blobUrls.forEach(URL.revokeObjectURL); blobUrls = nextUrls; photoSignature = signature;
  } catch (e) { online(false); notice(e.message); }
  finally { refreshing = false; }
}
function uuid() {
  // randomUUID is unavailable on many plain-HTTP LAN origins; getRandomValues works there.
  const b = crypto.getRandomValues(new Uint8Array(16)); b[6] = (b[6] & 15) | 64; b[8] = (b[8] & 63) | 128;
  const h = [...b].map(x => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0,8)}-${h.slice(8,12)}-${h.slice(12,16)}-${h.slice(16,20)}-${h.slice(20)}`;
}
function enqueue(files) {
  notice('');
  for (const file of files) {
    const video = /\.(mp4|mov)$/i.test(file.name);
    const limit = video ? 1024 ** 3 : 40 * 1024 ** 2;
    if (!file.size || file.size > limit) { notice(`${file.name}：檔案不可為空，大小上限 ${video ? '1 GiB' : '40 MiB'}。`); continue; }
    const row = document.createElement('div'); row.className = 'queue-row';
    const label = document.createElement('div'); label.className = 'queue-label';
    const name = document.createElement('span'); name.textContent = file.name;
    const status = document.createElement('span'); status.className = 'queue-status'; status.textContent = '等待傳送';
    const progress = document.createElement('progress'); progress.max = 100; progress.value = 0;
    label.append(name, status); row.append(label, progress); $('queue').append(row);
    pending.push({file, id: uuid(), row, status, progress});
  }
  drain();
}
function send(job) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest(); xhr.open('PUT', `/api/uploads/${job.id}`); xhr.timeout = /\.(mp4|mov)$/i.test(job.file.name) ? 0 : 180000;
    xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-File-Name', encodeURIComponent(job.file.name));
    xhr.upload.onprogress = e => { if (e.lengthComputable) { const pct = Math.round(e.loaded / e.total * 100); job.progress.value = pct; job.status.textContent = pct === 100 ? '電腦正在確認…' : `${pct}%`; } };
    xhr.onload = () => { if (xhr.status >= 200 && xhr.status < 300) resolve(); else { let msg = `上傳失敗 ${xhr.status}`; try { msg = JSON.parse(xhr.responseText).detail || msg; } catch {} reject(Error(msg)); } };
    xhr.onerror = () => reject(Error('連線中斷，請確認 Wi-Fi 後重試'));
    xhr.ontimeout = () => reject(Error('傳送逾時，請重試'));
    xhr.send(job.file);
  });
}
async function drain() {
  if (working) return;
  working = true;
  while (pending.length) {
    const job = pending.shift(); job.status.textContent = '傳送中…';
    try { await send(job); job.status.textContent = '✓ 電腦已收到'; job.progress.value = 100; job.file = null; online(true); refresh(); }
    catch (e) {
      job.status.textContent = '傳送未完成'; notice(e.message);
      const retry = document.createElement('button'); retry.className = 'retry'; retry.textContent = '重試這張';
      retry.onclick = () => { retry.remove(); job.status.textContent = '等待傳送'; pending.push(job); drain(); };
      job.row.append(retry);
    }
  }
  working = false;
}
$('camera').onclick = () => $('camera-input').click();
$('choose').onclick = () => $('files-input').click();
for (const id of ['camera-input', 'files-input']) $(id).onchange = e => { enqueue([...e.target.files]); e.target.value = ''; };
$('refresh').onclick = () => { photoSignature = ''; refresh(); };
$('network').onchange = () => { $('qr').src = `/api/qr/${$('network').value}`; $('copy-result').textContent = ''; };
$('copy').onclick = async () => {
  const url = connections[Number($('network').value)].url;
  try { await navigator.clipboard.writeText(url); $('copy-result').textContent = '已複製'; }
  catch { window.prompt('複製以下手機連結', url); }
};
window.addEventListener('beforeunload', e => { if (working || pending.length) { e.preventDefault(); e.returnValue = ''; } });
// ── Desktop only: AI auto-run switch and the task list sent from the phone app ──
const STATUS_TEXT = {queued: '排隊中', running: '執行中', done: '完成', failed: '失敗', cancelled: '已取消'};
const shotUrls = new Map();
let taskSignature = '';
async function loadAgentSettings() {
  try {
    const r = await fetch('/api/agent-settings'); if (!r.ok) throw Error();
    const s = await r.json();
    $('auto-enabled').checked = s.auto_enabled; $('budget').value = s.budget_usd;
    const env = [s.claude_found ? 'Claude ✓' : 'Claude 未安裝', s.fusion.reachable ? `Fusion ✓ ${s.fusion.document || ''}` : 'Fusion 未連線'];
    $('agent-env').textContent = env.join(' · ');
    $('agent').hidden = false;
  } catch { notice('AI 任務設定無法讀取'); }
}
async function saveAgentSettings() {
  const budget = Math.min(50, Math.max(0.5, Number($('budget').value) || 3));
  $('budget').value = budget;
  const r = await fetch('/api/agent-settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({auto_enabled: $('auto-enabled').checked, budget_usd: budget})});
  $('agent-saved').textContent = r.ok ? '已儲存' : '儲存失敗';
  setTimeout(() => { $('agent-saved').textContent = ''; }, 2000);
}
$('auto-enabled').onchange = saveAgentSettings;
$('budget').onchange = saveAgentSettings;
async function refreshTasks() {
  if (!isDesktop || !token || $('agent').hidden) return;
  try {
    const data = await (await api('/api/tasks?limit=10')).json();
    const signature = JSON.stringify(data.items.map(t => [t.id, t.status, t.has_screenshot]));
    $('tasks-empty').hidden = data.items.length > 0;
    if (signature === taskSignature) return;
    const rows = document.createDocumentFragment();
    for (const task of data.items) {
      const row = document.createElement('article'); row.className = 'task';
      const body = document.createElement('div');
      const head = document.createElement('div'); head.className = 'task-head';
      const status = document.createElement('span'); status.className = `task-status ${task.status}`; status.textContent = STATUS_TEXT[task.status] || task.status;
      const meta = document.createElement('span'); meta.className = 'small';
      meta.textContent = `${task.mode === 'auto' ? '自動' : '排隊'} · ${task.photo_names.length} 張照片 · ${new Date(task.created).toLocaleString()}${task.cost_usd ? ` · US$${task.cost_usd.toFixed(2)}` : ''}`;
      head.append(status, meta);
      const prompt = document.createElement('p'); prompt.className = 'task-prompt'; prompt.textContent = task.prompt;
      const reply = document.createElement('p'); reply.className = 'task-reply';
      reply.textContent = [task.reply, task.status === 'failed' || task.status === 'cancelled' ? task.error : '', task.screenshot_error].filter(Boolean).join('\n');
      body.append(head, prompt, reply);
      if (task.status === 'queued' || task.status === 'running') {
        const cancel = document.createElement('button'); cancel.className = 'retry'; cancel.textContent = '取消任務';
        cancel.onclick = async () => { cancel.disabled = true; await fetch(`/api/tasks/${task.id}/cancel`, {method: 'POST', headers: auth()}); taskSignature = ''; refreshTasks(); };
        body.append(cancel);
      }
      row.append(body);
      if (task.has_screenshot) {
        const img = document.createElement('img'); img.alt = 'Fusion 截圖';
        if (!shotUrls.has(task.id)) {
          try { shotUrls.set(task.id, URL.createObjectURL(await (await api(`/api/tasks/${task.id}/screenshot`)).blob())); } catch {}
        }
        if (shotUrls.has(task.id)) { img.src = shotUrls.get(task.id); row.append(img); }
      }
      rows.append(row);
    }
    $('tasks').replaceChildren(rows); taskSignature = signature;
  } catch (e) { notice(e.message); }
}
async function init() {
  if (isDesktop) {
    try {
      const r = await fetch('/api/pairing'); if (!r.ok) throw Error('配對資訊無法取得');
      const data = await r.json(); token = data.token; connections = data.connections;
      $('folder').textContent = `儲存位置：${data.folder}（依日期分類）`;
      connections.forEach((c, i) => { const opt = document.createElement('option'); opt.value = i; opt.textContent = `${c.label} · ${new URL(c.url).hostname}`; $('network').append(opt); });
      if (connections.length) { $('qr').src = '/api/qr/0'; $('pairing').hidden = false; }
      else notice('尚未找到區域網路位址，請連上 Wi-Fi 後重新啟動接收器。');
    } catch (e) { notice(e.message); }
    await loadAgentSettings();
  }
  $('unpaired').hidden = !!token; $('sender').hidden = !token; $('received').hidden = !token;
  await refresh(); await refreshTasks();
  setInterval(() => { if (!document.hidden && !working) { refresh(); refreshTasks(); } }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { refresh(); refreshTasks(); } });
}
init();
