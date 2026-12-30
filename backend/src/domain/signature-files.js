import { constants } from 'node:fs';
import { lstat, open } from 'node:fs/promises';
import { resolve } from 'node:path';
import { createHash } from 'node:crypto';
import { equal } from '../auth/crypto.js';

const maxBytes = 9 * 1024 * 1024;
export const signaturePath = (root, key) => {
  if (!/^[a-f0-9]{32}$/.test(key)) throw new Error('Signature image unavailable.');
  return resolve(root, key + '.png');
};

export async function readSignature(root, version) {
  const path = signaturePath(root, version.storage_key);
  if (!(await lstat(path)).isFile()) throw new Error('Signature image unavailable.');
  const file = await open(path, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0) | (constants.O_NONBLOCK ?? 0));
  try {
    const stats = await file.stat();
    if (!stats.isFile() || stats.size <= 0 || stats.size > maxBytes) throw new Error('Signature image unavailable.');
    const bytes = Buffer.alloc(stats.size);
    let read = 0;
    while (read < bytes.length) {
      const result = await file.read(bytes, read, bytes.length - read, null);
      if (!result.bytesRead) break;
      read += result.bytesRead;
    }
    if (read !== bytes.length || !equal(createHash('sha256').update(bytes).digest('hex'), version.sha256)) {
      throw new Error('Signature image unavailable.');
    }
    return bytes;
  } finally {
    await file.close();
  }
}
