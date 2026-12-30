import { createInterface } from 'node:readline/promises';
import { Writable } from 'node:stream';
import { z } from 'zod';
import { loadConfig } from '../config.js';
import { database, one, rows, schemaReady, transaction } from '../db/mysql.js';
import { accountStatus, issueRecovery } from '../domain/admin-accounts.js';
import { auditAdmin } from '../domain/events.js';
import { equal, hashPassword } from './crypto.js';
import { audit, normalize } from './repository.js';
import { password } from './routes.js';

const scopes = ['academic','accounts','invitations','settings','audit'];

async function privatePassword(prompt) {
  if (!process.stdin.isTTY) throw new Error('Use an interactive terminal to enter the password.');
  const silent = new Writable({ write(_data, _encoding, callback) { callback(); } });
  const input = createInterface({ input: process.stdin, output: silent, terminal: true, historySize: 0 });
  process.stdout.write(prompt);
  try { return await input.question(''); }
  finally {
    input.close();
    process.stdout.write('\n');
  }
}

async function createAdmin(pool, identifier, parameters) {
  const [displayName, ...requested] = parameters;
  const name = z.string().trim().min(1).max(160).parse(displayName);
  const permissions = requested.length ? z.array(z.enum(scopes)).parse(requested) : scopes;
  const supplied = password.parse(await privatePassword('New administrator password: '));
  if (!equal(supplied, await privatePassword('Confirm password: '))) throw new Error('The passwords must match.');
  const hash = await hashPassword(supplied);
  await transaction(pool, async db => {
    const account = await rows(db, "INSERT INTO account (identifier,password_hash,role,active) VALUES (?,?,'admin',0)",
      [identifier,hash]);
    await rows(db, 'INSERT INTO administrator (account_id,name,scopes) VALUES (?,?,?)',
      [account.insertId,name,[...new Set(permissions)].join(',')]);
    await audit(db,'account_provisioned','admin',account.insertId);
    await auditAdmin(db,'account_provisioned',`account:${account.insertId}`);
  });
  console.log('Administrator created inactive. Verify the account before activation.');
}

async function main() {
  const [operation, raw, ...parameters] = process.argv.slice(2);
  if (!['create-admin','set-active','issue-recovery'].includes(operation) || !raw) {
    throw new Error('Use create-admin IDENTIFIER "Display name" [scopes...], set-active IDENTIFIER active|inactive, or issue-recovery IDENTIFIER.');
  }
  const identifier = normalize(raw);
  if (!identifier) throw new Error('Enter a valid institutional identifier.');
  const config = loadConfig();
  const pool = database(config.database);
  try {
    if (!await schemaReady(pool)) throw new Error('Apply the V2 schema and import existing signatures before provisioning.');
    if (operation==='create-admin') {
      await createAdmin(pool,identifier,parameters);
      return;
    }
    if (operation==='set-active') {
      const state=z.enum(['active','inactive']).parse(parameters[0]);
      const value=await transaction(pool,async db=>{
        const account=await one(db,'SELECT id FROM account WHERE identifier=? FOR UPDATE',[identifier]);
        if(!account)throw new Error('Account could not be found.');
        return accountStatus(db,null,account.id,state==='active',{operator:true});
      });
      console.log(value.active?'Account activated.':'Account deactivated and sessions revoked.');
      return;
    }
    const proof=await transaction(pool,async db=>{
      const account=await one(db,'SELECT id FROM account WHERE identifier=? AND active=1 FOR UPDATE',[identifier]);
      if(!account)throw new Error('Active account could not be found.');
      return issueRecovery(db,null,account.id,true);
    });
    console.log('Deliver this single-use code privately within 30 minutes.');
    console.log(proof.code);
  } finally { await pool.end(); }
}

main().catch(error=>{
  const message=error instanceof z.ZodError?'Check the account arguments and password requirements.'
    :error.code==='ER_DUP_ENTRY'?'An account already exists with that identifier.'
    :error.code?'Check the database connection and operator privileges.':error.message;
  console.error(message);
  process.exitCode=1;
});
