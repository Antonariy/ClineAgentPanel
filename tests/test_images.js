// Проверка markdown-картинок: ![alt](url) -> <img>, защита от чужих схем.
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..');

const html = fs.readFileSync(path.join(root, 'static', 'index.html'), 'utf8');
const start = html.indexOf('const HTML_ESCAPES');
const endMarker = "return html.join('');";
const end = html.indexOf(endMarker);
const source = `${html.slice(start, end + endMarker.length)}\n}`;
const api = new Function(`${source}; return { renderMarkdown, safeImageSrc };`)();

const cases = [
  ['обычная картинка сессии', 'вот скриншот:\n\n![shot](/session_demo/img.png)\n\nготово'],
  ['https-картинка', '![внешняя](https://example.com/a.png)'],
  ['без alt', '![](/session_demo/img.png)'],
  ['javascript: недопустим', '![x](javascript:alert(1))'],
  ['data-url недопустим', '![x](data:text/html;base64,PHNjcmlwdD4=)'],
  ['не картинка', '![x](/etc/passwd)'],
  ['текст рядом', 'до ![a](/s/i.png) после'],
];

let failed = 0;
for (const [name, input] of cases) {
  const out = api.renderMarkdown(input);
  const hasImg = /<img src="[^"]+" alt="[^"]*" loading="lazy">/.test(out);
  console.log(`\n### ${name}\n${out}`);
  const expectImg = !/javascript:|data:text|passwd/.test(input);
  if (hasImg !== expectImg) {
    console.log(`  ОШИБКА: ожидали img=${expectImg}, получили ${hasImg}`);
    failed += 1;
  }
  // опасно только если схема попала в атрибут, а не осталась текстом
  if (/(src|href)="\s*(javascript|data:text)/i.test(out)) {
    console.log('  ОШИБКА: небезопасная схема попала в атрибут');
    failed += 1;
  }
}
console.log(`\nитого ошибок: ${failed}`);
process.exitCode = failed === 0 ? 0 : 2;