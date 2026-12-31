import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { isIP } from 'node:net';
import { database, one, rows, schemaReady, tidbCapabilities, tidbChecks } from './mysql.js';

const baseline = readFileSync(new URL('./tidb-baseline.sql', import.meta.url), 'utf8')
  .replace(/^--[^\n]*\n/, '').trim().split(/;\s*\n/).map(statement => statement.replace(/;$/, '').trim());
const tables = baseline.map(statement => /^CREATE TABLE IF NOT EXISTS `([a-z_0-9]+)`/.exec(statement)[1]);
const identifier = name => '`' + name.replaceAll('`', '``') + '`';
const metadata = {
  columns: `SELECT TABLE_NAME AS table_name, COLUMN_NAME AS name, COLUMN_TYPE AS type, IS_NULLABLE AS nullable,
      COLLATION_NAME AS collation, CHARACTER_SET_NAME AS charset, CHARACTER_MAXIMUM_LENGTH AS max_length,
      CASE WHEN DATA_TYPE IN ('tinyint','smallint','mediumint','int','bigint') THEN NULL ELSE NUMERIC_PRECISION END AS precision_value,
      NUMERIC_SCALE AS scale_value, DATETIME_PRECISION AS datetime_precision, COLUMN_DEFAULT AS default_value,
      REPLACE(GENERATION_EXPRESSION,'NULL','null') AS generated_expression, EXTRA AS extra
    FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME, ORDINAL_POSITION`,
  indexes: `SELECT TABLE_NAME AS table_name, INDEX_NAME AS name, COLUMN_NAME AS column_name, NON_UNIQUE AS non_unique,
      SEQ_IN_INDEX AS position, SUB_PART AS prefix_length, COLLATION AS direction
    FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX`,
  relations: `SELECT k.TABLE_NAME AS table_name,k.CONSTRAINT_NAME AS name,k.COLUMN_NAME AS column_name,
      k.REFERENCED_TABLE_NAME AS referenced_table,k.REFERENCED_COLUMN_NAME AS referenced_column,
      r.UPDATE_RULE AS update_rule,r.DELETE_RULE AS delete_rule,k.ORDINAL_POSITION AS position,
      CASE WHEN k.REFERENCED_TABLE_SCHEMA=DATABASE() THEN 'local' ELSE k.REFERENCED_TABLE_SCHEMA END AS reference_schema
    FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r
      ON r.CONSTRAINT_SCHEMA=k.CONSTRAINT_SCHEMA AND r.TABLE_NAME=k.TABLE_NAME AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME
    WHERE k.TABLE_SCHEMA=DATABASE() AND k.REFERENCED_TABLE_NAME IS NOT NULL
    ORDER BY k.TABLE_NAME, k.CONSTRAINT_NAME, k.ORDINAL_POSITION`,
  checks: `SELECT TABLE_NAME AS table_name, CONSTRAINT_NAME AS name, ENFORCED AS enforced
    FROM information_schema.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_TYPE='CHECK'
    ORDER BY TABLE_NAME, CONSTRAINT_NAME`,
};

async function tableNames(db) {
  return (await rows(db, `SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_TYPE='BASE TABLE' ORDER BY TABLE_NAME`)).map(record => record.name);
}

async function checksOnTidb(db) {
  const result = [];
  for (const table of tables) result.push(...await tidbChecks(db, table));
  return result.sort((a, b) => (a.table_name + '.' + a.name).localeCompare(b.table_name + '.' + b.name, 'en'));
}

export async function initializeTidb(db, { fresh = false } = {}) {
  await tidbCapabilities(db);
  const existing = await tableNames(db);
  if (existing.some(table => !tables.includes(table))) throw new Error('Choose a dedicated TiDB schema for JSREC-FORM.');
  if (existing.includes('alembic_version')) {
    const versions = await rows(db, 'SELECT version_num FROM alembic_version');
    if (versions.length && (versions.length !== 1 || versions[0].version_num !== '0018')) {
      throw new Error('The TiDB destination contains an incompatible Alembic revision.');
    }
  }
  for (const statement of baseline) {
    await db.query(statement + (/ NOT NULL AUTO_INCREMENT\b/.test(statement) ? ' AUTO_ID_CACHE=1' : ''));
  }
  const recorded = await checksOnTidb(db);
  if (recorded.filter(record => record.enforced === 'YES').length !== 28) {
    throw new Error('The TiDB baseline is missing enforced CHECK constraints.');
  }
  if (fresh) {
    await rows(db, "INSERT INTO alembic_version (version_num) VALUES ('0018') ON DUPLICATE KEY UPDATE version_num=version_num");
    await rows(db, 'INSERT INTO jsrec_v2_revision (version,applied_at) VALUES (1,UTC_TIMESTAMP()) ON DUPLICATE KEY UPDATE version=version');
  }
}

function sourceConfig(env) {
  const { JSREC_SOURCE_MYSQL_HOST: host, JSREC_SOURCE_MYSQL_PORT: port = '3306', JSREC_SOURCE_MYSQL_USER: user,
    JSREC_SOURCE_MYSQL_PASSWORD: password, JSREC_SOURCE_MYSQL_DATABASE: schema, JSREC_SOURCE_MYSQL_SSL_CA: ca } = env;
  if (!host || !user || password === undefined || !schema || !/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
    throw new Error('Set JSREC_SOURCE_MYSQL_HOST, PORT, USER, PASSWORD and DATABASE for an isolated MySQL 8.4 restore.');
  }
  if (!['localhost', '127.0.0.1', '::1'].includes(host) && !ca) {
    throw new Error('Set JSREC_SOURCE_MYSQL_SSL_CA for the remote MySQL restore.');
  }
  if (ca && isIP(host)) throw new Error('Use the MySQL restore hostname for TLS identity verification.');
  return { host, port: Number(port), user, password, database: schema, ssl: ca ?
    { ca: readFileSync(ca), rejectUnauthorized: true, verifyIdentity: true, minVersion: 'TLSv1.2' } : undefined };
}

function baselineRecords(records) {
  return records.filter(record => !(record.table_name === 'approval_decision' &&
    ['legacy_unsigned', 'ck_approval_signature_required'].includes(record.name)));
}

function comparable(kind, records) {
  if (kind === 'columns') return records;
  const normalized = kind === 'indexes' ? records.map(record => ({ ...record, non_unique: Number(record.non_unique) })) : records;
  return normalized.sort((a, b) => (a.table_name + '.' + a.name).localeCompare(b.table_name + '.' + b.name, 'en')
    || Number(a.position ?? 0) - Number(b.position ?? 0));
}

async function compareSchemas(source, target) {
  const expected = [...tables].sort().join(',');
  if ((await tableNames(source)).join(',') !== expected || (await tableNames(target)).join(',') !== expected) {
    throw new Error('The MySQL source and TiDB destination must contain the 45 JSREC baseline tables.');
  }
  const audited = {};
  for (const [kind, query] of Object.entries(metadata)) {
    const sourceRows = comparable(kind, await rows(source, query));
    const targetRows = comparable(kind, baselineRecords(kind === 'checks' ? await checksOnTidb(target) : await rows(target, query)));
    if (JSON.stringify(sourceRows) !== JSON.stringify(targetRows)) {
      const mismatch = sourceRows.findIndex((row, index) => JSON.stringify(row) !== JSON.stringify(targetRows[index]));
      const table = sourceRows[mismatch]?.table_name ?? targetRows[sourceRows.length]?.table_name;
      throw new Error('TiDB differs from the MySQL ' + kind + ' baseline at ' + (table ?? 'the metadata row count') + '.');
    }
    audited[kind] = sourceRows;
  }
  return audited;
}

async function scan(db, select, receive) {
  const stream = db.connection.query({ sql: select, rowsAsArray: true }).stream({ highWaterMark: 4 });
  const digest = createHash('sha256');
  let count = 0;
  for await (const row of stream) {
    digest.update(JSON.stringify(row.map(value => Buffer.isBuffer(value) ? { bytes: value.toString('base64') } : value)) + '\n');
    if (receive) await receive(row);
    count++;
  }
  return { count, digest: digest.digest('hex') };
}

async function copyTable(source, target, table, columns, primaryKey, copy) {
  const name = identifier(table);
  const listed = columns.map(identifier).join(',');
  const approval = table === 'approval_decision';
  const writable = listed + (approval ? ',legacy_unsigned' : '');
  const select = 'SELECT ' + listed + ' FROM ' + name + (table === 'jsrec_v2_revision' ? ' WHERE version=1' : '') +
    ' ORDER BY ' + primaryKey.map(identifier).join(',');
  const pending = [];
  let bytes = 0;
  async function flush() {
    if (!pending.length) return;
    const tuple = '(' + Array(pending[0].length).fill('?').join(',') + ')';
    await rows(target, 'INSERT INTO ' + name + ' (' + writable + ') VALUES ' + pending.map(() => tuple).join(','), pending.flat());
    pending.length = 0;
    bytes = 0;
  }
  const original = await scan(source, select, copy ? async row => {
    const size = row.reduce((total, value) => total + (Buffer.isBuffer(value) ? value.length : Buffer.byteLength(String(value))), 0);
    if (pending.length >= 100 || bytes + size > 1024 * 1024) await flush();
    if (size > 5 * 1024 * 1024) await target.query('SET SESSION tidb_txn_entry_size_limit=10485760');
    if (approval) {
      const unsigned = row[columns.indexOf('decision')] === 'approve' && row[columns.indexOf('signature_version_id')] === null;
      pending.push([...row, Number(unsigned)]);
    } else pending.push(row);
    bytes += size;
  } : null);
  await flush();
  const restored = await scan(target, select);
  if (original.count !== restored.count || original.digest !== restored.digest) {
    throw new Error('The copied row counts or values differ for ' + table + '. Keep the source and investigate the isolated destination.');
  }
  return restored.count;
}

export async function transferTidb(pool, env, { copy }) {
  const sourcePool = database(sourceConfig(env));
  let source;
  let target;
  try {
    if (!await schemaReady(sourcePool)) throw new Error('The source must be a MySQL 8.4 V2 revision 1 restore with existing signature BLOBs.');
    await tidbCapabilities(pool);
    if (copy) {
      for (const table of await tableNames(pool)) {
        if (await one(pool, 'SELECT 1 AS populated FROM ' + identifier(table) + ' LIMIT 1')) {
          throw new Error('The TiDB destination already contains data. Use a new empty schema for a copy.');
        }
      }
      await initializeTidb(pool);
    }
    source = await sourcePool.getConnection();
    target = await pool.getConnection();
    const audit = await compareSchemas(source, target);
    await source.query('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ');
    await source.query('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY');
    let total = 0;
    for (const table of tables) {
      const columns = audit.columns.filter(record => record.table_name === table && !/GENERATED/i.test(record.extra)).map(record => record.name);
      const primaryKey = audit.indexes.filter(record => record.table_name === table && record.name === 'PRIMARY').map(record => record.column_name);
      try {
        total += await copyTable(source, target, table, columns, primaryKey, copy);
      } catch (error) {
        if (!error.code) throw error;
        throw new Error('Data transfer failed for ' + table + ' (' + error.code + '). Keep the source and use a new empty destination for another copy.');
      }
      if (copy && audit.columns.some(record => record.table_name === table && /auto_increment/i.test(record.extra))) {
        const ddl = await one(source, 'SHOW CREATE TABLE ' + identifier(table));
        const next = /\bAUTO_INCREMENT=(\d+)/i.exec(ddl['Create Table'])?.[1];
        if (next) await target.query('ALTER TABLE ' + identifier(table) + ' AUTO_INCREMENT=' + next);
      }
    }
    const { images, invalid } = await one(target, `SELECT COUNT(*) AS images,
      COALESCE(SUM(i.version_id IS NULL OR LOWER(v.sha256)<>SHA2(i.content,256)),0) AS invalid FROM signature_version v
      LEFT JOIN signature_version_image i ON i.version_id=v.id`);
    if (Number(invalid)) throw new Error('One or more TiDB signature BLOBs do not match their historical version digest.');
    const { total: legacy } = await one(target, 'SELECT COUNT(*) AS total FROM approval_decision WHERE legacy_unsigned=1');
    return { tables: tables.length, rows: total, indexes: new Set(audit.indexes.map(row => row.table_name + '.' + row.name)).size,
      foreignKeys: new Set(audit.relations.map(row => row.table_name + '.' + row.name)).size, checks: audit.checks.length,
      signatureImages: Number(images), legacyUnsigned: Number(legacy) };
  } finally {
    if (target) target.destroy();
    if (source) source.destroy();
    await sourcePool.end();
  }
}
