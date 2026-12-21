// Проверка formatDuration.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');

const html = fs.readFileSync(path.join(root, 'static', 'index.html'), 'utf8');
const start = html.indexOf('// Длительность хода');
const endMarker = "return rest ? `${hours} ч ${rest} мин` : `${hours} ч`;";
const end = html.indexOf(endMarker);
if (start < 0 || end < 0) {
  console.log('НЕ НАЙДЕНА formatDuration');
  process.exit(1);
}
const source = `${html.slice(start, end + endMarker.length)}\n}`;
const formatDuration = new Function(`${source}; return formatDuration;`)();

const cases = [
  [0, '<1 с'],
  [400, '<1 с'],
  [1000, '1 с'],
  [3000, '3 с'],
  [59000, '59 с'],
  [60000, '1 мин'],
  [65000, '1 мин 05 с'],
  [125000, '2 мин 05 с'],
  [3600000, '1 ч'],
  [3900000, '1 ч 5 мин'],
  [null, ''],
  [NaN, ''],
  [-5, ''],
];

let failed = 0;
for (const [ms, expected] of cases) {
  const got = formatDuration(ms);
  const ok = got === expected;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${String(ms)} -> ${JSON.stringify(got)} (ждали ${JSON.stringify(expected)})`);
  if (!ok) failed += 1;
}
console.log(`итого ошибок: ${failed}`);
process.exitCode = failed === 0 ? 0 : 2;