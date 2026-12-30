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

export async function transaction(pool, work) {
  const connection = await pool.getConnection();
  try {
    await connection.query('SET TRANSACTION ISOLATION LEVEL READ COMMITTED');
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
    (SELECT COUNT(*) FROM account WHERE 1=0) AS account_check,
    (SELECT COUNT(*) FROM semester_sheet WHERE 1=0) AS sheet_check`);
  return /^8\.4\./.test(result.version) && result.revision === '0018';
}
