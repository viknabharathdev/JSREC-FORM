import { createApp } from './app.js';
import { loadConfig } from './config.js';
import { database, schemaReady } from './db/mysql.js';
import { verifyTidbRuntime } from './db/tidb-grants.js';

async function main() {
  const config = loadConfig();
  const pool = database(config.database);
  try {
    if (!await schemaReady(pool).catch(() => false)) {
      throw new Error('Check the configured database connection, migration revision and private signature import.');
    }
    if (config.database.engine === 'tidb') await verifyTidbRuntime(pool);
  } catch (error) {
    await pool.end();
    throw error.code ? new Error('Check the TiDB runtime account grants and connectivity.') : error;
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
