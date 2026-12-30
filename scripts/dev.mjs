import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = new URL('../', import.meta.url);
const vite = fileURLToPath(new URL('./node_modules/vite/bin/vite.js', root));
const services = [
  spawn(process.execPath, ['--watch', '--env-file-if-exists=../.env', 'src/server.js'],
    { cwd: new URL('backend/', root), stdio: 'inherit' }),
  spawn(process.execPath, [vite, '--host', '127.0.0.1'],
    { cwd: new URL('frontend/', root), stdio: 'inherit' }),
];

let stopped = false;
function stop(status) {
  if (stopped) return;
  stopped = true;
  process.exitCode = status;
  for (const service of services) if (service.exitCode === null) service.kill();
}
for (const service of services) {
  service.once('error', error => { console.error(error.message); stop(1); });
  service.once('exit', code => stop(code ?? 1));
}
process.once('SIGINT', () => stop(0));
process.once('SIGTERM', () => stop(0));
