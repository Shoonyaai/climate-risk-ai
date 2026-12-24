import { resolve } from 'node:path'
// __BUILD__ goes on every data URL, so a new deploy never mixes new code with data a browser cached from an older one.
export default { base: './', define: { __BUILD__: JSON.stringify(String(Date.now())) }, build: { target: 'es2022', chunkSizeWarningLimit: 900, rollupOptions: { input: { india: resolve(import.meta.dirname, 'index.html'), uk: resolve(import.meta.dirname, 'uk.html'), us: resolve(import.meta.dirname, 'us.html'), ca: resolve(import.meta.dirname, 'ca.html') } } }, worker: { format: 'es' } }
