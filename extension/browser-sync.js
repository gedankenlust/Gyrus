const syncAlarm = 'gyrus-browser-sync';
let operations = Promise.resolve();

function enqueue(operation) {
  const result = operations.then(operation);
  operations = result.catch(() => {});
  return result;
}

async function fetchFolder(code) {
  let response;
  try {
    response = await fetch('http://127.0.0.1:8080/api/browser-sync/snapshot', {
      method: 'POST',
      headers: { 'X-Gyrus-Token': code },
      signal: AbortSignal.timeout(10000)
    });
  } catch {
    return { status: 'syncOffline' };
  }
  if (response.status === 401) return { status: 'syncInvalidCode' };
  if (!response.ok) return { status: 'syncError' };
  return { folder: await response.json() };
}

function httpURL(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function matchesRecord(node, record) {
  return node?.title === '' && node.url === record.url &&
    node.parentId === record.parentId && node.dateAdded === record.dateAdded;
}

async function mirrorFolder(folder) {
  const [root] = await chrome.bookmarks.getTree();
  const bars = root.children.filter(node => node.folderType === 'bookmarks-bar');
  const bar = bars.find(node => !node.syncing) ?? bars[0] ??
    root.children.find(node => node.id === '1' && !node.folderType && !node.url);
  if (!bar?.children) throw new Error('Bookmarks bar unavailable');

  const prefix = `gyrus-link:${folder.folder_id}:`;
  const links = new Map(folder.links.map(link => [prefix + link.id, httpURL(link.url)]));
  const byId = new Map(bar.children.map(node => [node.id, node]));
  const existing = new Map();
  for (const node of bar.children) {
    if (node.url) existing.set(node.url, (existing.get(node.url) ?? 0) + 1);
  }

  const stored = await chrome.storage.local.get(null);
  for (const [key, record] of Object.entries(stored)) {
    if (!key.startsWith(prefix)) continue;
    const node = byId.get(record.id);
    if (matchesRecord(node, record)) {
      const destination = links.get(key);
      if (destination === node.url) {
        links.delete(key);
        continue;
      }
      // Check again before removing a bookmark that may have been edited or moved.
      const [current] = await chrome.bookmarks.get(node.id).catch(() => []);
      if (matchesRecord(current, record)) {
        await chrome.bookmarks.remove(current.id);
        existing.set(current.url, existing.get(current.url) - 1);
      }
    }
    await chrome.storage.local.remove(key);
  }

  for (const [key, url] of links) {
    if (!url || existing.get(url) > 0) continue;
    const node = await chrome.bookmarks.create({ parentId: bar.id, title: '', url });
    const record = { id: node.id, parentId: node.parentId, url: node.url, dateAdded: node.dateAdded };
    await chrome.storage.local.set({ [key]: record });
    existing.set(node.url, 1);
  }
}

async function sync(connection, folder) {
  let status;
  try {
    if (!await chrome.permissions.contains({ permissions: ['bookmarks'] })) {
      status = 'syncPermissionRequired';
    } else {
      const result = folder ? { folder } : await fetchFolder(connection.code);
      status = result.status;
      if (result.folder) {
        await mirrorFolder(result.folder);
        connection.name = result.folder.name;
        status = 'syncUpToDate';
      }
    }
  } catch {
    status = 'syncError';
  }
  await chrome.storage.local.set({ syncConnection: connection, syncStatus: status });
  return { status };
}

async function restoreAlarm() {
  const { syncConnection } = await chrome.storage.local.get('syncConnection');
  if (syncConnection && !await chrome.alarms.get(syncAlarm)) {
    await chrome.alarms.create(syncAlarm, { periodInMinutes: 1 });
  }
}

async function handleMessage(message) {
  switch (message?.action) {
    case 'connect': {
      const code = message.code;
      if (typeof code !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(code)) {
        return { status: 'syncInvalidCode' };
      }
      const result = await fetchFolder(code);
      if (!result.folder) return { status: result.status };
      const state = await sync({ code, name: result.folder.name }, result.folder);
      await restoreAlarm();
      return state;
    }
    case 'refresh': {
      const { syncConnection } = await chrome.storage.local.get('syncConnection');
      return syncConnection ? sync(syncConnection) : { status: 'syncDisconnected' };
    }
    case 'disconnect':
      await chrome.alarms.clear(syncAlarm);
      await chrome.storage.local.remove(['syncConnection', 'syncStatus']);
      await chrome.permissions.remove({ permissions: ['bookmarks'] });
      return { status: 'syncDisconnected' };
    default:
      return { status: 'syncError' };
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.url !== chrome.runtime.getURL('options.html')) return;
  enqueue(() => handleMessage(message)).then(respond, () => respond({ status: 'syncError' }));
  return true;
});
if (chrome.alarms) {
  chrome.alarms.onAlarm.addListener(alarm => {
    if (alarm.name === syncAlarm) enqueue(() => handleMessage({ action: 'refresh' })).catch(() => {});
  });
  chrome.runtime.onStartup.addListener(() => enqueue(restoreAlarm).catch(() => {}));
  enqueue(restoreAlarm).catch(() => {});
}
