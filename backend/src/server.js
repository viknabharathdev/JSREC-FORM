import { createApp } from './app.js';
import { loadConfig } from './config.js';
import { database, schemaReady } from './db/mysql.js';

async function main() {
  const config = loadConfig();
  const pool = database(config.database);
  let ready = false;
  try { ready = await schemaReady(pool); } catch { /* Display an actionable error without exposing driver context. */ }
  if (!ready) {
    await pool.end();
    throw new Error('Check MySQL 8.4 connectivity, apply V2 migrations to revision 0018, and import private V1 signatures.');
  }
  const server = createApp(config, pool).listen(config.port, config.host, () => {
    console.log(`JSREC-FORM V2 is listening on ${config.host}:${config.port}`);
  });
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.once(signal, () => server.close(() => { void pool.end(); }));
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
