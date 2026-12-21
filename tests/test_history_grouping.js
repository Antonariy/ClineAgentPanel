// Тест группировки истории: сколько реплик «вы» и как склеены инструменты.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');

const html = fs.readFileSync(path.join(root, 'static', 'index.html'), 'utf8');
const start = html.indexOf('// Группировка истории');
const endMarker = 'return entries;';
const end = html.indexOf(endMarker);
if (start < 0 || end < 0) {
  console.log('НЕ НАЙДЕНА функция buildEntries');
  process.exit(1);
}
const source = `${html.slice(start, end + endMarker.length)}\n}`;
const buildEntries = new Function(`${source}; return buildEntries;`)();

const messages = [
  { role: 'user', content: [{ type: 'text', text: 'первый запрос' }] },
  { role: 'assistant', content: [{ type: 'thinking', thinking: 't' },
                                 { type: 'tool_use', id: 'c1', name: 'run_commands', input: { a: 1 } }] },
  { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'c1', name: 'run_commands', content: 'вывод 1' }] },
  { role: 'assistant', content: [{ type: 'tool_use', id: 'c2', name: 'read_files', input: { b: 2 } }] },
  { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'c2', name: 'read_files', content: 'вывод 2' }] },
  { role: 'assistant', content: [{ type: 'text', text: 'готово' }] },
  { role: 'user', content: [{ type: 'text', text: 'второй запрос' }] },
  { role: 'assistant', content: [{ type: 'text', text: 'ок' }] },
];

const entries = buildEntries(messages);
console.log('всего блоков:', entries.length, '(ожидаем 4: запрос, ход агента, запрос, ответ)');
console.log('блоков "вы":', entries.filter((e) => e.role === 'user').length, '(ожидаем 2)');
console.log('блоков агента:', entries.filter((e) => e.role === 'assistant').length, '(ожидаем 2)');
entries.forEach((entry, i) => {
  const blocks = entry.blocks || [];
  const results = entry.results || [];
  const toolUses = blocks.filter((b) => b.type === 'tool_use').length;
  const texts = blocks.filter((b) => b.type === 'text').map((b) => b.text);
  console.log(
    `  ${i}: ${entry.role} | блоков=${blocks.length} | tool_use=${toolUses} | результатов=${results.length}` +
      ` | текст=${JSON.stringify(texts)}`,
  );
});

// проверка: пустых пользовательских блоков быть не должно
const emptyUsers = entries.filter(
  (e) => e.role === 'user' && !e.blocks.some((b) => b.type === 'text' && String(b.text || '').trim()),
);
console.log('пустых блоков "вы":', emptyUsers.length, '(ожидаем 0)');
process.exitCode = emptyUsers.length === 0 &&
  entries.filter((e) => e.role === 'user').length === 2 ? 0 : 2;