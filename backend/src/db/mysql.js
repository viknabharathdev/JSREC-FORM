import mysql from 'mysql2/promise';

const engines = new WeakMap();
export const engineFor = db => engines.get(db) ?? 'mysql';
export const revisionFor = db => engineFor(db) === 'tidb' ? 2 : 1;

export function database(config) {
  const { engine = 'mysql', ...options } = config;
  if (engine === 'tidb' && (!options.ssl?.rejectUnauthorized || !options.ssl.verifyIdentity)) {
    throw new Error('TiDB requires verified TLS.');
  }
  const pool = mysql.createPool({
    connectionLimit: 10, queueLimit: 30, connectTimeout: 8000, ...options,
    charset: 'utf8mb4', timezone: 'Z', dateStrings: true, multipleStatements: false,
  });
  engines.set(pool, engine);
  return pool;
}

export async function rows(db, sql, parameters = []) {
  if (engineFor(db) === 'tidb' && /\bLIMIT \d+ OFFSET \?\s*$/i.test(sql)) {
    // mysql2 sends JavaScript numbers as DOUBLE. TiDB accepts only integer literals or types in LIMIT.
    const offset = parameters.at(-1);
    if (!Number.isSafeInteger(offset) || offset < 0) throw new Error('Invalid SQL pagination offset.');
    sql = sql.replace(/\?\s*$/, String(offset));
    parameters = parameters.slice(0, -1);
  }
  const [result] = await db.execute(sql, parameters);
  return result;
}

export async function one(db, sql, parameters = []) {
  return (await rows(db, sql, parameters))[0] ?? null;
}

export async function transaction(pool, work, { snapshot = false, largeEntry = false } = {}) {
  const connection = await pool.getConnection();
  const engine = engineFor(pool);
  engines.set(connection, engine);
  const increaseLimit = engine === 'tidb' && largeEntry;
  try {
    if (increaseLimit) await connection.query('SET SESSION tidb_txn_entry_size_limit=10485760');
    await connection.query(snapshot ? 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ' : 'SET TRANSACTION ISOLATION LEVEL READ COMMITTED');
    if (engine === 'tidb') await connection.query('BEGIN PESSIMISTIC');
    else await connection.beginTransaction();
    try {
      const result = await work(connection);
      await connection.commit();
      return result;
    } catch (error) {
      try { await connection.rollback(); } catch { connection.destroy(); }
      throw error;
    }
  } finally {
    if (increaseLimit) {
      try { await connection.query('SET SESSION tidb_txn_entry_size_limit=DEFAULT'); }
      catch { connection.destroy(); }
    }
    connection.release();
  }
}

export async function tidbCapabilities(db) {
  const server = await one(db, `SELECT VERSION() AS version, @@GLOBAL.tidb_enable_check_constraint AS checks_enabled,
    @@GLOBAL.tidb_enable_foreign_key AS foreign_keys_enabled, @@SESSION.foreign_key_checks AS foreign_key_checks`);
  const [, major, minor] = server.version.match(/TiDB-v(\d+)\.(\d+)/i) ?? [];
  if (!(Number(major) > 8 || Number(major) === 8 && Number(minor) >= 5)) {
    throw new Error('CP-023 requires TiDB 8.5 or later.');
  }
  if (!Number(server.checks_enabled) || !Number(server.foreign_keys_enabled) || !Number(server.foreign_key_checks)) {
    throw new Error('TiDB requires CHECK constraints and foreign key enforcement to be enabled before migration or startup.');
  }
  return server;
}

export async function tidbChecks(db, table) {
  const record = await one(db, 'SHOW CREATE TABLE `' + table.replaceAll('`', '``') + '`');
  return record['Create Table'].split('\n').flatMap(line => {
    const check = /^\s*CONSTRAINT `([^\x60]+)` CHECK /.exec(line);
    return check ? [{ table_name: table, name: check[1], enforced: /\bNOT ENFORCED\b/i.test(line) ? 'NO' : 'YES' }] : [];
  });
}

export async function schemaReady(db) {
  const result = await one(db, `SELECT VERSION() AS version,
    (SELECT version_num FROM alembic_version LIMIT 1) AS revision,
    (SELECT MAX(version) FROM jsrec_v2_revision) AS v2_revision,
    EXISTS (SELECT 1 FROM signature_version v LEFT JOIN signature_version_image i
      ON i.version_id=v.id WHERE i.version_id IS NULL) AS unmigrated_signatures`);
  if (result.revision !== '0018' || Number(result.v2_revision) !== revisionFor(db) || Number(result.unmigrated_signatures)) return false;
  if (engineFor(db) === 'mysql') return /^8\.4\./.test(result.version);
  await tidbCapabilities(db);
  const constraint = (await tidbChecks(db, 'approval_decision')).find(check => check.name === 'ck_approval_signature_required');
  return constraint?.enforced === 'YES';
}
