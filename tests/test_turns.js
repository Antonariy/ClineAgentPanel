// Проверка turnOutcome на реальной истории (hist.json) и на синтетике.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');

const html = fs.readFileSync(path.join(root, 'static', 'index.html'), 'utf8');
const start = html.indexOf('// Конец хода:');
const endMarker = "return { kind: 'open', index: -1 };";
const end = html.indexOf(endMarker);
if (start < 0 || end < 0) {
  console.log('НЕ НАЙДЕНА turnOutcome');
  process.exit(1);
}
const source = `${html.slice(start, end + endMarker.length)}\n}`;
const turnOutcome = new Function(`${source}; return turnOutcome;`)();

const cases = [
  ['финальный отчёт', [
    { type: 'thinking', thinking: 't' },
    { type: 'tool_use', name: 'run_commands', id: 'c1' },
    { type: 'thinking', thinking: 't2' },
    { type: 'text', text: 'Готово: всё сделано.' },
  ], 'report'],
  ['вопрос пользователю', [
    { type: 'thinking', thinking: 't' },
    { type: 'tool_use', name: 'run_commands', id: 'c1' },
    { type: 'tool_use', name: 'ask_question', id: 'c2', input: { question: 'Какой вариант?' } },
  ], 'question'],
  ['ход оборван вызовом', [
    { type: 'thinking', thinking: 't' },
    { type: 'tool_use', name: 'run_commands', id: 'c1' },
  ], 'open'],
  ['только текст', [{ type: 'text', text: 'просто ответ' }], 'report'],
  ['текст, потом вызов', [
    { type: 'text', text: 'сейчас посмотрю' },
    { type: 'tool_use', name: 'read_files', id: 'c1' },
  ], 'open'],
];

let failed = 0;
for (const [name, blocks, expected] of cases) {
  const got = turnOutcome(blocks);
  const ok = got.kind === expected;
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${name}: ожидали ${expected}, получили ${got.kind} (index=${got.index})`);
  if (!ok) failed += 1;
}

// реальная история (если рядом лежит hist.json — дамп session.messages)
const histPath = path.join(root, 'hist.json');
if (fs.existsSync(histPath)) {
  const raw = fs.readFileSync(histPath, 'utf8').replace(/^\uFEFF/, '');
  const messages = JSON.parse(raw).messages;
  const asBlocks = (m) => (Array.isArray(m.content) ? m.content : []);
  let turns = 0;
  const kinds = {};
  let current = [];
  for (const message of messages) {
    const blocks = asBlocks(message);
    const onlyResults = blocks.length && blocks.every((b) => b.type === 'tool_result');
    if (message.role === 'user' && !onlyResults) {
      if (current.length) {
        turns += 1;
        const kind = turnOutcome(current).kind;
        kinds[kind] = (kinds[kind] || 0) + 1;
      }
      current = [];
      continue;
    }
    current.push(...blocks);
  }
  if (current.length) {
    turns += 1;
    const kind = turnOutcome(current).kind;
    kinds[kind] = (kinds[kind] || 0) + 1;
  }
  console.log(`\nреальная история: ходов ${turns}, распределение ${JSON.stringify(kinds)}`);
} else {
  console.log('\nhist.json нет — проверяем только синтетику');
}
console.log(`итого ошибок: ${failed}`);
process.exitCode = failed === 0 ? 0 : 2;