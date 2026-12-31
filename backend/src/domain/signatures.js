import { createHash, randomBytes } from 'node:crypto';
import sharp from 'sharp';
import { equal } from '../auth/crypto.js';
import { lockedAccount } from '../auth/service.js';
import { one, rows, transaction } from '../db/mysql.js';
import { invalid, notFound } from '../http/contracts.js';

const formats = { 'image/png': 'png', 'image/jpeg': 'jpeg', 'image/webp': 'webp' };
export const imageTypes = Object.keys(formats);
const limit = 1024 * 1024;
const checksum = bytes => createHash('sha256').update(bytes).digest('hex');

export async function readStoredSignature(db, version) {
  const stored = await one(db, 'SELECT content FROM signature_version_image WHERE version_id=?', [version.id]);
  if (!stored || !equal(checksum(stored.content), version.sha256)) throw new Error('The historical signature image is unavailable.');
  return stored.content;
}

export async function normalizeSignature(contents, mediaType) {
  if (!Buffer.isBuffer(contents) || !contents.length || contents.length > limit || !formats[mediaType]) {
    throw invalid('Choose a PNG, JPEG, or WebP image up to 1 MiB.');
  }
  let data;
  let info;
  try {
    const image = sharp(contents, { limitInputPixels: 2_000_000, failOn: 'warning' });
    const metadata = await image.metadata();
    if (metadata.format !== formats[mediaType] || (metadata.pages ?? 1) !== 1) throw new Error('Invalid image format');
    ({ data, info } = await image.autoOrient().ensureAlpha().png().toBuffer({ resolveWithObject: true }));
  } catch {
    throw invalid('Use a valid single-frame PNG, JPEG, or WebP image.');
  }
  if (info.width > 2000 || info.height > 1000) throw invalid('Signature dimensions must fit within 2000 × 1000 pixels.');
  return data;
}

export async function replaceSignature(pool, actor, bytes) {
  return transaction(pool, async db => {
    const account = await lockedAccount(db, actor);
    await one(db, 'SELECT id FROM faculty WHERE id=? FOR UPDATE', [account.faculty_id]);
    await rows(db, 'UPDATE signature_version SET active_slot=NULL WHERE reviewer_id=? AND active_slot=1', [account.faculty_id]);
    const key = randomBytes(16).toString('hex');
    const version = await rows(db, `INSERT INTO signature_version (reviewer_id,storage_key,sha256,created_at,activated_at,active_slot)
      VALUES (?,?,?,UTC_TIMESTAMP(),UTC_TIMESTAMP(),1)`, [account.faculty_id, key, checksum(bytes)]);
    await rows(db, 'INSERT INTO signature_version_image (version_id,content) VALUES (?,?)', [version.insertId, bytes]);
    return { id: version.insertId };
  }, { largeEntry: bytes.length > 5 * 1024 * 1024 });
}

export async function ownSignature(db, actor, versionId) {
  const version = await one(db, 'SELECT id,sha256 FROM signature_version WHERE id=? AND reviewer_id=?', [versionId, actor.facultyId]);
  if (!version) throw notFound();
  return readStoredSignature(db, version);
}
