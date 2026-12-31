import { engineFor, one, rows, tidbCapabilities, tidbChecks } from './mysql.js';

const tables = [
  `CREATE TABLE IF NOT EXISTS jsrec_v2_revision (
    version INT PRIMARY KEY,
    applied_at DATETIME NOT NULL
  ) ENGINE=InnoDB`,
  `CREATE TABLE IF NOT EXISTS signature_version_image (
    version_id INT PRIMARY KEY,
    content MEDIUMBLOB NOT NULL,
    CONSTRAINT fk_v2_signature_image_version FOREIGN KEY (version_id) REFERENCES signature_version(id),
    CONSTRAINT ck_v2_signature_image_size CHECK (OCTET_LENGTH(content) BETWEEN 1 AND 9437184)
  ) ENGINE=InnoDB`,
  `CREATE TABLE IF NOT EXISTS advisor_intake (
    application_id INT PRIMARY KEY,
    advisor_id INT NOT NULL,
    informed BOOLEAN NOT NULL,
    recorded_at DATETIME NOT NULL,
    CONSTRAINT fk_v2_advisor_intake_application FOREIGN KEY (application_id) REFERENCES application(id),
    CONSTRAINT fk_v2_advisor_intake_advisor FOREIGN KEY (advisor_id) REFERENCES faculty(id),
    CONSTRAINT ck_v2_advisor_intake_informed CHECK (informed IN (0,1))
  ) ENGINE=InnoDB`,
];
const immutable = ['signature_version_image', 'advisor_intake'];

export async function migrateV2(pool) {
  if (engineFor(pool) === 'tidb') return migrateTidb(pool);
  const connection = await pool.getConnection();
  try {
    const { name } = await one(connection, "SELECT CONCAT('jsrec-v2:', LEFT(DATABASE(), 50)) AS name");
    const { acquired } = await one(connection, 'SELECT GET_LOCK(?,10) AS acquired', [name]);
    if (!acquired) throw new Error('Another database migration is in progress.');
    try {
      const base = await one(connection, 'SELECT VERSION() AS engine,version_num FROM alembic_version');
      if (!/^8\.4\./.test(base?.engine) || base.version_num !== '0018') {
        throw new Error('V2 migration requires MySQL 8.4 and V1 schema revision 0018.');
      }
      for (const statement of tables) await rows(connection, statement);
      for (const table of immutable) {
        for (const event of ['UPDATE', 'DELETE']) {
          await connection.query(`CREATE TRIGGER IF NOT EXISTS ${table}_no_${event.toLowerCase()}
            BEFORE ${event} ON ${table} FOR EACH ROW
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Historical record is immutable'`);
        }
      }
      await rows(connection, `INSERT INTO jsrec_v2_revision (version,applied_at) VALUES (1,UTC_TIMESTAMP())
        ON DUPLICATE KEY UPDATE version=version`);
    } finally {
      try { await one(connection, 'SELECT RELEASE_LOCK(?)', [name]); } catch { connection.destroy(); }
    }
  } finally { connection.release(); }
}

async function migrateTidb(db) {
  await tidbCapabilities(db);
  const base = await one(db, 'SELECT version_num FROM alembic_version');
  if (base?.version_num !== '0018') throw new Error('Initialize or copy the Alembic 0018 baseline before applying TiDB migrations.');
  for (const statement of tables) await rows(db, statement);
  const { revision } = await one(db, 'SELECT MAX(version) AS revision FROM jsrec_v2_revision');
  if (![1, 2].includes(Number(revision))) throw new Error('The TiDB destination requires a recognized V2 revision.');
  const constraint = (await tidbChecks(db, 'approval_decision')).find(check => check.name === 'ck_approval_signature_required');
  if (constraint?.enforced !== 'YES') throw new Error('Initialize the TiDB destination with the enforced approval signature constraint.');
  if (Number(revision) === 2) return;
  await rows(db, 'INSERT INTO jsrec_v2_revision (version,applied_at) VALUES (2,UTC_TIMESTAMP()) ON DUPLICATE KEY UPDATE version=version');
}
