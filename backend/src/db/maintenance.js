import { constants } from 'node:fs';
import { mkdir, writeFile } from 'node:fs/promises';
import { loadConfig } from '../config.js';
import { database, rows } from './mysql.js';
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
          await rows(pool, 'INSERT INTO signature_version_image (version_id,content) VALUES (?,?)', [version.id, data]);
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

async function run() {
  const config = loadConfig();
  const pool = database(config.database);
  try {
    switch (process.argv[2]) {
      case 'migrate':
        await migrateV2(pool);
        console.log('V2 schema revision 1 is ready.');
        break;
      case 'import-signatures':
        console.log(`Verified and imported ${await transfer(pool, config, false)} private images.`);
        break;
      case 'export-signatures':
        console.log(`Verified or exported ${await transfer(pool, config, true)} private images.`);
        break;
      default: throw new Error('Choose migrate, import-signatures, or export-signatures.');
    }
  } finally { await pool.end(); }
}

run().catch(error => {
  const message = error.code ? 'Check the MySQL credentials, required schema and private signature directory.' : error.message;
  console.error(message);
  process.exitCode = 1;
});
