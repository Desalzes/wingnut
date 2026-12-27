/** @OnlyCurrentDoc
 * Bound to a dedicated Google Doc, not to a historical research note.
 * GitHub is authoritative; this is a read-only research mirror for Gemini.
 */
const WINGNUT = {
  repo: 'Desalzes/wingnut',
  title: 'Wingnut — Gemini live source mirror',
  main: 'main',
  research: 'docs/external-research-queue-2026-12-20',
  cap: 800000,
  handler: 'syncWingnut'
};

function githubJson_(path, optional404) {
  const res = UrlFetchApp.fetch('https://api.github.com/repos/' + WINGNUT.repo + path, {
    headers: { Accept: 'application/vnd.github+json' }, muteHttpExceptions: true
  });
  if (optional404 && res.getResponseCode() === 404) return null;
  if (res.getResponseCode() !== 200) throw Error('GitHub HTTP ' + res.getResponseCode() + ': ' + path);
  return JSON.parse(res.getContentText());
}

function snapshot_(ref, optional) {
  const commit = githubJson_('/commits/' + encodeURIComponent(ref), optional);
  if (!commit) return null;
  if (!/^[a-f0-9]{40}$/.test(commit.sha)) throw Error('Invalid commit SHA');
  const tree = githubJson_('/git/trees/' + commit.sha + '?recursive=1');
  if (tree.truncated) throw Error('Truncated GitHub tree; refusing incomplete sync');
  return {sha: commit.sha, files: tree.tree.filter(x => x.type === 'blob').sort((a,b) => a.path.localeCompare(b.path))};
}

function textFile_(f) {
  return (f.mode === '100644' || f.mode === '100755') &&
    (/\.(md|py|json|yaml|yml|sh|cff|txt|toml|ini|cfg|csv|tsv|rst|sv|v|vhd|vhdl|tcl|sby|gs|js|ts|html|css|lean|tex|lock)$/i.test(f.path) ||
    /(^|\/)(LICENSE|NOTICE|COPYING|Makefile|Dockerfile|CODEOWNERS|\.gitignore|\.gitattributes)$/.test(f.path));
}

function materialize_(snap, files) {
  const result = [];
  for (let i = 0; i < files.length; i += 20) {
    const batch = files.slice(i, i + 20);
    const requests = batch.map(f => ({
      url: 'https://raw.githubusercontent.com/' + WINGNUT.repo + '/' + snap.sha + '/' +
        f.path.split('/').map(encodeURIComponent).join('/'),
      muteHttpExceptions: true
    }));
    const responses = UrlFetchApp.fetchAll(requests);
    for (let j = 0; j < batch.length; j++) {
      const f = batch[j], res = responses[j];
      if (res.getResponseCode() !== 200 || res.getContent().length !== f.size)
        throw Error('Incomplete file: ' + f.path + ' HTTP ' + res.getResponseCode());
      const content = res.getContentText('UTF-8');
      if (content.indexOf('\u0000') !== -1) throw Error('Unexpected binary file: ' + f.path);
      result.push('=== FILE: ' + f.path + ' | blob ' + f.sha + ' ===\n' + content + '\n=== END FILE ===');
    }
  }
  return result;
}

function assembleWingnut_() {
  const main = snapshot_(WINGNUT.main, false);
  const research = snapshot_(WINGNUT.research, true);
  const mainByPath = new Map(main.files.map(f => [f.path,f.sha]));
  const mainText = main.files.filter(textFile_);
  const omitted = main.files.filter(f => !textFile_(f));
  const pending = research ? research.files.filter(f =>
    f.path.startsWith('research/') && mainByPath.get(f.path) !== f.sha) : [];
  const pendingText = pending.filter(textFile_);
  const totalBytes = mainText.concat(pendingText).reduce((n,f) => n + f.size,0);
  if (totalBytes > WINGNUT.cap) throw Error('Snapshot exceeds safe size; split into multiple managed docs before syncing');
  const lines = [
    WINGNUT.title,
    'MANAGED MIRROR — do not edit; create research notes separately.',
    'Canonical GitHub repo: https://github.com/' + WINGNUT.repo,
    'MAIN COMMIT: ' + main.sha,
    'PENDING RESEARCH BRANCH: ' + WINGNUT.research + ' | ' + (research ? research.sha : 'not found (possibly merged/deleted)'),
    'Explicitly scoped to public main and changed research/ files on the named branch. No credentials, private repositories, untracked files, or other branches.',
    'Files not embedded below are listed so binary artifacts can be retrieved directly from GitHub.',
    'MAIN EMBEDDED FILES: ' + mainText.length,
    'MAIN OMITTED FILES: ' + omitted.length,
    ...omitted.map(f => 'OMITTED: ' + f.path + ' | ' + f.size + ' bytes | https://github.com/' + WINGNUT.repo + '/blob/' + main.sha + '/' + f.path),
    '',
    '===== MAIN SOURCE =====',
    ...materialize_(main,mainText),
    '',
    '===== PENDING RESEARCH (NOT MERGED; NOT AUTHORITATIVE) =====',
    'PENDING EMBEDDED FILES: ' + pendingText.length,
    ...pending.filter(f => !textFile_(f)).map(f => 'OMITTED PENDING: ' + f.path + ' | ' + f.size + ' bytes | https://github.com/' + WINGNUT.repo + '/blob/' + research.sha + '/' + f.path),
    ...materialize_(research || main,pendingText)
  ];
  const content = lines.join('\n');
  if (content.length > WINGNUT.cap) throw Error('Rendered document exceeds safe limit; previous snapshot preserved');
  return content;
}

function syncWingnut() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) throw Error('Another sync is running');
  try {
    const doc = DocumentApp.getActiveDocument();
    if (!doc || doc.getName() !== WINGNUT.title) throw Error('Bind to a dedicated doc named exactly: ' + WINGNUT.title);
    const body = doc.getBody();
    const old = body.getText();
    if (old.trim() && !old.startsWith(WINGNUT.title + '\nMANAGED MIRROR'))
      throw Error('Refusing to overwrite a non-managed document; use a new blank doc');
    const next = assembleWingnut_(); // Fetch and validate everything before modifying Docs.
    if (old === next) return 'Unchanged';
    body.setText(next);
    doc.saveAndClose();
    return 'Updated ' + next.length + ' characters';
  } finally {
    lock.releaseLock();
  }
}

function installWingnutSync() {
  const result = syncWingnut(); // First run must succeed before scheduling.
  const old = ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === WINGNUT.handler);
  const trigger = ScriptApp.newTrigger(WINGNUT.handler).timeBased().everyHours(6).create();
  old.forEach(t => ScriptApp.deleteTrigger(t));
  return result + '; scheduled every 6 hours (' + trigger.getUniqueId() + ')';
}

function uninstallWingnutSync() {
  ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === WINGNUT.handler)
    .forEach(t => ScriptApp.deleteTrigger(t));
}
