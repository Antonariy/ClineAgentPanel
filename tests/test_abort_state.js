// Контракт кнопки остановки: она активна только для running-сессии.
const fs = require('fs');
const path = require('path');

const html = fs.readFileSync(path.join(__dirname, '..', 'static', 'index.html'), 'utf8');
const start = html.indexOf('function sessionCanAbort');
const end = html.indexOf('\n}', start);
if (start < 0 || end < 0) {
  console.log('НЕ НАЙДЕНА функция sessionCanAbort');
  process.exit(1);
}
const source = `${html.slice(start, end + 2)}; return sessionCanAbort;`;
const sessionCanAbort = new Function(source)();

const cases = [
  ['running', { status: 'running' }, true],
  ['idle', { status: 'idle' }, false],
  ['completed', { status: 'completed' }, false],
  ['failed', { status: 'failed' }, false],
  ['missing', null, false],
];

let failures = 0;
for (const [name, session, expected] of cases) {
  const actual = sessionCanAbort(session);
  const ok = actual === expected;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${name}: ${actual}`);
  if (!ok) failures += 1;
}
console.log(`RESULT: ${failures ? 'FAIL' : 'OK'}`);
process.exitCode = failures ? 2 : 0;