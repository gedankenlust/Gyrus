const message = (key, substitutions) => chrome.i18n.getMessage(key, substitutions);
document.documentElement.lang = chrome.i18n.getUILanguage();
document.querySelectorAll('[data-i18n]').forEach(element => {
  element.textContent = message(element.dataset.i18n);
});

const pair = document.getElementById('pair');
const input = document.getElementById('code');
const status = document.getElementById('status');
const connected = document.getElementById('connected');
const folder = document.getElementById('folder');
const controls = [...document.querySelectorAll('button, input')];
let busy = false;

async function render(state) {
  const { syncConnection, syncStatus } = await chrome.storage.local.get(['syncConnection', 'syncStatus']);
  connected.hidden = !syncConnection;
  pair.hidden = Boolean(syncConnection) && syncStatus !== 'syncInvalidCode';
  folder.textContent = syncConnection ? message('syncFolder', [syncConnection.name]) : '';
  status.textContent = message(state ?? syncStatus ?? 'syncDisconnected');
}

async function run(operation) {
  if (busy) return;
  busy = true;
  controls.forEach(control => { control.disabled = true; });
  status.textContent = message('syncWorking');
  try {
    const result = await operation();
    await render(result.status);
  } catch {
    status.textContent = message('syncError');
  } finally {
    busy = false;
    controls.forEach(control => { control.disabled = false; });
  }
}

pair.addEventListener('submit', event => {
  event.preventDefault();
  run(async () => {
    const granted = await chrome.permissions.request({ permissions: ['bookmarks'] });
    if (!granted) return { status: 'syncPermissionRequired' };
    const result = await chrome.runtime.sendMessage({ action: 'connect', code: input.value.trim() });
    if (result.status === 'syncUpToDate') input.value = '';
    return result;
  });
});
document.getElementById('refresh').addEventListener('click', () => run(async () => {
  const granted = await chrome.permissions.request({ permissions: ['bookmarks'] });
  if (!granted) return { status: 'syncPermissionRequired' };
  return chrome.runtime.sendMessage({ action: 'refresh' });
}));
document.getElementById('disconnect').addEventListener('click', () => run(async () => {
  input.value = '';
  return chrome.runtime.sendMessage({ action: 'disconnect' });
}));
chrome.storage.onChanged.addListener(changes => {
  if (!busy && (changes.syncStatus || changes.syncConnection)) render().catch(() => {});
});
render().catch(() => { status.textContent = message('syncError'); });
