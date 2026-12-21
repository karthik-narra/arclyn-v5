import { build } from 'esbuild'
import { mkdir, copyFile } from 'node:fs/promises'
await mkdir('dist/ui', { recursive: true })
await build({
  entryPoints: [
    'frontend/app.js',
    'frontend/browser-worker.js',
    'frontend/qwen-worker.js',
    'frontend/demo.js',
    'frontend/theme.js',
    'frontend/style.css',
    'frontend/assistant.css',
    'frontend/arclyn.css',
  ],
  outdir: 'dist/ui',
  bundle: true,
  minify: true,
  target: 'es2022',
  format: 'esm',
})
for (const name of ['index.html', 'demo.html', 'logo.svg', 'example.json'])
  await copyFile('frontend/' + name, 'dist/ui/' + name)
