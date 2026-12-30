import mysql from 'mysql2/promise';

export function database(config) {
  return mysql.createPool({
    ...config, charset: 'utf8mb4', timezone: 'Z', dateStrings: true, multipleStatements: false,
    connectionLimit: 10, queueLimit: 30, connectTimeout: 3000,
  });
}

export async function rows(db, sql, parameters = []) {
  const [result] = await db.execute(sql, parameters);
  return result;
}

export async function one(db, sql, parameters = []) {
  return (await rows(db, sql, parameters))[0] ?? null;
}

export async function transaction(pool, work, { snapshot = false } = {}) {
  const connection = await pool.getConnection();
  try {
    await connection.query(snapshot ? 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ' : 'SET TRANSACTION ISOLATION LEVEL READ COMMITTED');
    await connection.beginTransaction();
    try {
      const result = await work(connection);
      await connection.commit();
      return result;
    } catch (error) {
      try { await connection.rollback(); } catch { connection.destroy(); }
      throw error;
    }
  } finally {
    connection.release();
  }
}

export async function schemaReady(db) {
  const result = await one(db, `SELECT VERSION() AS version,
    (SELECT version_num FROM alembic_version LIMIT 1) AS revision,
    (SELECT MAX(version) FROM jsrec_v2_revision) AS v2_revision,
    EXISTS (SELECT 1 FROM signature_version v LEFT JOIN signature_version_image i
      ON i.version_id=v.id WHERE i.version_id IS NULL) AS unmigrated_signatures`);
  return /^8\.4\./.test(result.version) && result.revision === '0018' && result.v2_revision === 1 && !result.unmigrated_signatures;
}
