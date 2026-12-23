import { resolve } from 'node:path'
export default { base: './', build: { target: 'es2022', chunkSizeWarningLimit: 900, rollupOptions: { input: { india: resolve(import.meta.dirname, 'index.html'), uk: resolve(import.meta.dirname, 'uk.html') } } }, worker: { format: 'es' } }
