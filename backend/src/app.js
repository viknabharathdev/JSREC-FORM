import { randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import express from 'express';
import helmet from 'helmet';
import { security as apiSecurity } from './auth/http.js';
import { accountRoutes, authRoutes } from './auth/routes.js';
import { revisionFor, schemaReady } from './db/mysql.js';
import { adminRoutes } from './http/admin-routes.js';
import { ApiError, errors, notFound, respond } from './http/contracts.js';
import { pdfPermissionRoutes, pdfRoutes } from './http/pdf-routes.js';
import { facultyRoutes, hodRoutes, signatureRoutes, staffRecords } from './http/staff-routes.js';
import { notificationRoutes, paymentRoutes, reviewRoutes, studentRoutes } from './http/workflow-routes.js';

export function createApp(config, pool, logger = record => console.log(JSON.stringify(record))) {
  const app = express();
  app.disable('x-powered-by');
  app.set('trust proxy', config.trustedHops);
  app.use(helmet({
    contentSecurityPolicy: { directives: {
      defaultSrc: ["'self'"], objectSrc: ["'none'"], frameSrc: ["'self'"],
      imgSrc: ["'self'", 'data:', 'blob:'],
      upgradeInsecureRequests: config.secure ? [] : null,
    } },
    strictTransportSecurity: config.secure ? undefined : false,
  }));
  app.use((req, res, next) => {
    req.requestId = randomUUID();
    res.set('X-Request-Id', req.requestId);
    const started = performance.now();
    res.on('finish', () => logger({
      event: 'request', requestId: req.requestId, method: req.method, status: res.statusCode,
      durationMs: Math.round(performance.now() - started),
    }));
    next();
  });

  app.get('/health', (_req, res) => respond(res, { status: 'ok' }));
  const api = express.Router();
  api.get('/ready', async (_req, res) => {
    let ready;
    try { ready = await schemaReady(pool); } catch { ready = false; }
    res.set('Cache-Control', 'no-store');
    if (!ready) throw new ApiError(503, 'database_unavailable',
      'The configured database is unavailable or its schema is out of date. Check connection settings, migrations and signature import.');
    respond(res, { status: 'ready', schema: '0018', v2Revision: revisionFor(pool) });
  });
  const security = apiSecurity(config, pool);
  api.use(security.context, security.csrf);
  api.use(express.json({ limit: '2mb' }));
  api.use('/auth', authRoutes(pool, config, security));
  api.use('/admin', adminRoutes(pool, config, security));
  api.use('/account', accountRoutes(pool, config, security));
  api.use('/faculty/classes/:classId/pdf-permissions', pdfPermissionRoutes(pool));
  api.use('/semesters', pdfRoutes(pool));
  api.use('/faculty', facultyRoutes(pool));
  api.use('/hod', hodRoutes(pool));
  api.use('/signatures', signatureRoutes(pool));
  api.use('/records', staffRecords(pool));
  api.use('/student', studentRoutes(pool, config));
  api.use('/reviews', reviewRoutes(pool, config));
  api.use('/payments', paymentRoutes(pool));
  api.use('/notifications', notificationRoutes(pool, config));
  api.use(() => { throw notFound(); });
  app.use('/api/v1', api);
  app.use('/api', () => { throw notFound(); });

  const index = join(config.staticDirectory, 'index.html');
  if (existsSync(index)) {
    app.use('/assets', express.static(join(config.staticDirectory, 'assets'), { immutable: true, maxAge: '1y' }));
    app.use(express.static(config.staticDirectory, { index: false }));
    app.get('/{*page}', (_req, res) => res.set('Cache-Control', 'no-cache').sendFile(index));
  }
  app.use(() => { throw notFound(); });
  app.use(errors(logger));
  return app;
}
