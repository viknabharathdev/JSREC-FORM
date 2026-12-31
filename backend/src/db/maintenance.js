import { constants } from 'node:fs';
import { mkdir, writeFile } from 'node:fs/promises';
import { loadConfig } from '../config.js';
import { database, revisionFor, rows, schemaReady, transaction } from './mysql.js';
import { grantTidbRuntime, verifyTidbRuntime } from './tidb-grants.js';
import { initializeTidb, transferTidb } from './tidb-transfer.js';
import { migrateV2 } from './v2-migrations.js';
import { readSignature, signaturePath } from '../domain/signature-files.js';
import { readStoredSignature } from '../domain/signatures.js';

async function transfer(pool, config, exporting) {
  let after = 0;
  let count = 0;
  for (;;) {
    const versions = await rows(pool, `SELECT v.id,v.storage_key,v.sha256 FROM signature_version v
      LEFT JOIN signature_version_image i ON i.version_id=v.id WHERE v.id>?
      AND (? OR i.version_id IS NULL) ORDER BY v.id LIMIT 50`, [after, exporting]);
    if (!versions.length) return count;
    for (const version of versions) {
      if (exporting) {
        const data = await readStoredSignature(pool, version);
        await mkdir(config.signatureDirectory, { recursive: true, mode: 0o700 });
        try {
          await writeFile(signaturePath(config.signatureDirectory, version.storage_key), data,
            { mode: 0o600, flag: constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL });
        } catch (error) {
          if (error.code !== 'EEXIST') throw error;
          await readSignature(config.signatureDirectory, version);
        }
      } else {
        const data = await readSignature(config.signatureDirectory, version);
        try {
          await transaction(pool, db => rows(db, 'INSERT INTO signature_version_image (version_id,content) VALUES (?,?)',
            [version.id, data]), { largeEntry: data.length > 5 * 1024 * 1024 });
        } catch (error) {
          if (error.code !== 'ER_DUP_ENTRY') throw error;
          await readStoredSignature(pool, version);
        }
      }
      after = version.id;
      count++;
    }
  }
}

async function tidbCommand(pool) {
  const mode = process.argv[3];
  if (mode === 'init') {
    await initializeTidb(pool, { fresh: true });
    await migrateV2(pool);
    console.log('TiDB initialized at Alembic 0018 and V2 revision 2.');
  } else if (mode === 'copy' || mode === 'verify') {
    const copying = mode === 'copy';
    const result = await transferTidb(pool, process.env, { copy: copying });
    if (copying) await migrateV2(pool);
    console.log(JSON.stringify({ operation: mode, ...result }));
  } else if (mode === 'grant' || mode === 'check') {
    if (!await schemaReady(pool)) throw new Error('Apply the TiDB revision and verify the signature import before granting or checking runtime access.');
    if (mode === 'grant') {
      await grantTidbRuntime(pool, process.env.JSREC_TIDB_RUNTIME_USER, process.env.JSREC_TIDB_RUNTIME_HOST);
      console.log('TiDB runtime privileges applied.');
    } else {
      await verifyTidbRuntime(pool);
      console.log('TiDB TLS connection, schema revision and runtime grants verified.');
    }
  } else throw new Error('Choose db:tidb init, copy, verify, grant or check.');
}

async function run() {
  const config = loadConfig();
  const pool = database(config.database);
  try {
    switch (process.argv[2]) {
      case 'migrate':
        await migrateV2(pool);
        console.log(`V2 schema revision ${revisionFor(pool)} is ready.`);
        break;
      case 'tidb':
        if (config.database.engine !== 'tidb') throw new Error('Set JSREC_DB_ENGINE=tidb to use the TiDB operator commands.');
        await tidbCommand(pool);
        break;
      case 'import-signatures':
        console.log(`Verified and imported ${await transfer(pool, config, false)} private images.`);
        break;
      case 'export-signatures':
        console.log(`Verified or exported ${await transfer(pool, config, true)} private images.`);
        break;
      default: throw new Error('Choose migrate, tidb, import-signatures, or export-signatures.');
    }
  } finally { await pool.end(); }
}

run().catch(error => {
  const message = error.code ?
    `Database or file operation failed (${error.code}). Check the selected engine, credentials, schema and private paths.` : error.message;
  console.error(message);
  process.exitCode = 1;
});
