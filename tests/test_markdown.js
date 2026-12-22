// Тест markdown-рендерера: вытаскиваем функции из index.html и проверяем вывод.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');

const html = fs.readFileSync(path.join(root, 'static', 'index.html'), 'utf8');
const start = html.indexOf('const HTML_ESCAPES');
const endMarker = 'return html.join(\'\');';
const end = html.indexOf(endMarker);
if (start < 0 || end < 0) {
  console.log('НЕ НАЙДЕНЫ функции markdown');
  process.exit(1);
}
const source = `${html.slice(start, end + endMarker.length)}\n}`;
// eslint-disable-next-line no-eval
const factory = new Function(`${source}; return { renderMarkdown, inlineMarkdown, unwrapUserInput };`);
const api = factory();

const samples = {
  'заголовок + список + код': `## Итог\n\nСделано:\n\n- первое **важное**\n- второе с \`inline code\`\n\n\`\`\`bash\nssh -R 172.17.0.1:18080:127.0.0.1:8080 tunnel@cline.panel.url\n\`\`\`\n\nГотово.`,
  'нумерованный + ссылка': `1. открыть [панель](https://cline.panel.url)\n2. ввести токен\n\n> примечание\n\n---\n\nконец`,
  'таблица': `| параметр | значение |\n|---|---|\n| порт | 8080 |\n| туннель | 18080 |`,
  'экранирование html': `опасно: <script>alert(1)</script> и <img src=x onerror=alert(2)>`,
  'курсив и зачёркнутый': `это *курсив*, это ~~удалено~~, а это __жирный__`,
  'обёртка user_input': `<user_input mode="act">тест. просто ответь ок.</user_input>`,
  'скрытие инструкции панели из истории': `сделай скриншот и покажи\n\n[PANEL_INTERNAL_INSTRUCTIONS]\nвнутренняя команда\n[/PANEL_INTERNAL_INSTRUCTIONS]`,
};

for (const [name, input] of Object.entries(samples)) {
  if (name === 'обёртка user_input' || name === 'скрытие инструкции панели из истории') {
    const out = api.unwrapUserInput(input);
    console.log(`\n### ${name}\n${JSON.stringify(out)}`);
    if (name === 'скрытие инструкции панели из истории'
      && (out !== 'сделай скриншот и покажи' || out.includes('внутренняя команда'))) {
      console.log('!!! СЛУЖЕБНАЯ ИНСТРУКЦИЯ ПОПАЛА В ВИДИМУЮ ИСТОРИЮ');
      process.exitCode = 2;
    }
    continue;
  }
  const out = api.renderMarkdown(input);
  console.log(`\n### ${name}\n${out}`);
  // реальные теги в выводе — признак дыры; &lt;script&gt; — это уже экранировано
  if (/<script|<img|javascript:/i.test(out)) {
    console.log('!!! XSS НЕ ЭКРАНИРОВАН');
    process.exitCode = 2;
  }
}
console.log('\nвсе проверки выполнены');