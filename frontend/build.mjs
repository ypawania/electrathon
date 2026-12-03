import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { build } from 'esbuild';

await mkdir('dist', { recursive: true });
await build({
  entryPoints: ['src/main.tsx'],
  bundle: true,
  minify: true,
  outdir: 'dist',
  target: 'es2022',
  define: { 'process.env.NODE_ENV': '"production"' },
});
const html = await readFile('index.html', 'utf8');
await writeFile('dist/index.html', html.replace('/src/main.tsx', '/main.js')
  .replace('</head>', '  <link rel="stylesheet" href="/main.css">\n  </head>'));
