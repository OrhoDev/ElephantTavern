/**
 * One-off CSS split (historical). Current src/index.css is Tailwind-only.
 * To re-run: restore a monolithic backup as src/index.css (with @tailwind + full rules),
 * then run this script. Output overwrites split files and index.css (Tailwind-only).
 * Post-split entry: main.jsx imports styles/*.css; components import co-located *.css.
 */
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(__dirname, '..');
const srcPath = path.join(root, 'src', 'index.css');
const raw = fs.readFileSync(srcPath, 'utf8');
const lines = raw.split(/\r?\n/);

function normalizeIndent(text) {
  return text
    .split('\n')
    .map((line) => {
      if (line.startsWith('        ')) return '  ' + line.slice(8);
      return line;
    })
    .join('\n');
}

/** Line numbers (1-based) of lines belonging to @keyframes blocks */
function findKeyframeLineSet() {
  const exclude = new Set();
  let i = 0;
  while (i < lines.length) {
    if (!lines[i].includes('@keyframes')) {
      i += 1;
      continue;
    }
    let depth = 0;
    let j = i;
    for (; j < lines.length; j += 1) {
      const L = lines[j];
      depth += (L.match(/\{/g) || []).length;
      depth -= (L.match(/\}/g) || []).length;
      if (j > i && depth === 0) break;
    }
    for (let k = i + 1; k <= j + 1; k += 1) exclude.add(k);
    i = j + 1;
  }
  return exclude;
}

const keyframeLines = findKeyframeLineSet();

function sliceLines(start1, end1) {
  const out = [];
  for (let n = start1; n <= end1; n += 1) {
    if (keyframeLines.has(n)) continue;
    out.push(lines[n - 1]);
  }
  return out.join('\n');
}

const tailwindBlock = lines.slice(0, 4).join('\n');
const tokensBlock = lines.slice(35, 53).join('\n'); // :root
const typoBlock = lines.slice(4, 34).join('\n'); // @font-face
const resetBlock = lines.slice(54, 80).join('\n'); // *, html, body, data-font-mode

const keyframesOnly = [];
for (let n = 1; n <= lines.length; n += 1) {
  if (keyframeLines.has(n)) keyframesOnly.push(lines[n - 1]);
}
const animationsContent = normalizeIndent(keyframesOnly.join('\n'));

// Ranges 1-based, inclusive (post-keyframes removal from slices uses filter)
const chatA = sliceLines(82, 1085);
const layoutB = sliceLines(1086, 2994);
const chatB = sliceLines(2995, 3690);
const componentsRest = sliceLines(3691, 5345);
const homeBlock = sliceLines(5346, 5846);
const forgeBlock = sliceLines(5848, 6105);
const studioBlock = sliceLines(6106, lines.length);

const chatContent = normalizeIndent([chatA, chatB].join('\n\n'));
const layoutContent = normalizeIndent(layoutB);
const componentsContent = normalizeIndent(componentsRest);
const homeContent = normalizeIndent(homeBlock);
const forgeContent = normalizeIndent(forgeBlock);
const studioContent = normalizeIndent(studioBlock);

fs.mkdirSync(path.join(root, 'src', 'styles'), { recursive: true });
fs.mkdirSync(path.join(root, 'src', 'styles', 'screens'), { recursive: true });

fs.writeFileSync(path.join(root, 'src', 'styles', 'tokens.css'), normalizeIndent(tokensBlock) + '\n');
fs.writeFileSync(path.join(root, 'src', 'styles', 'typography.css'), normalizeIndent(typoBlock) + '\n');
fs.writeFileSync(path.join(root, 'src', 'styles', 'reset.css'), normalizeIndent(resetBlock) + '\n');
fs.writeFileSync(path.join(root, 'src', 'styles', 'animations.css'), animationsContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'styles', 'layout.css'), layoutContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'styles', 'components.css'), componentsContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'home', 'home.css'), homeContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'components', 'nav', 'forge.css'), forgeContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'studio', 'studio.css'), studioContent + '\n');
fs.writeFileSync(path.join(root, 'src', 'components', 'play', 'chat.css'), chatContent + '\n');

// PostCSS: @import cannot follow @tailwind — load split files from main.jsx; co-located CSS from screen components.
fs.writeFileSync(srcPath, `${tailwindBlock}\n`);
console.log('split complete');
