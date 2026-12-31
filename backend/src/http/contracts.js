import { z, ZodError } from 'zod';

export class ApiError extends Error {
  constructor(status, code, message, fields) {
    super(message);
    Object.assign(this, { status, code, fields });
  }
}

export const invalid = (message, fields) => new ApiError(422, 'invalid_input', message, fields);
export const unauthorized = () => new ApiError(401, 'authentication_required', 'Sign in to continue.');
export const forbidden = (message = 'You do not have access to this workspace.') => new ApiError(403, 'access_denied', message);
export const notFound = () => new ApiError(404, 'not_found', 'The requested record could not be found.');
export const conflict = message => new ApiError(409, 'conflict', message);
export const respond = (res, data, status = 200) => res.status(status).json({ data });
export const id = z.union([z.number().int(), z.string().regex(/^[1-9][0-9]{0,9}$/).transform(Number)])
  .pipe(z.number().int().min(1).max(2147483647));
export const pageQuery = z.object({ page: z.coerce.number().int().min(1).max(100000).default(1),
  q: z.string().trim().max(160).default('') });
export const date = z.iso.date();
export const roles = z.enum(['admin', 'student', 'faculty', 'hod']);

export function errors(logger) {
  return (error, req, res, next) => {
    if (res.headersSent) return next(error);
    if (error instanceof ZodError) {
      const fields = {};
      for (const issue of error.issues) fields[issue.path.join('.') || 'form'] = issue.message;
      error = invalid('Review the highlighted fields.', fields);
    } else if (error.type === 'entity.parse.failed') {
      error = new ApiError(400, 'invalid_json', 'Send a valid JSON request.');
    } else if (error.type === 'entity.too.large') {
      error = new ApiError(413, 'payload_too_large', 'The request exceeds the permitted size.');
    } else if (['ER_DUP_ENTRY', 'ER_LOCK_DEADLOCK', 'ER_LOCK_WAIT_TIMEOUT'].includes(error.code) || error.errno === 9007) {
      error = conflict('The record changed while saving. Refresh and try again.');
    }
    if (error.retryAfter) res.set("Retry-After", String(error.retryAfter));
    if (!(error instanceof ApiError)) {
      logger({ event: 'request_error', requestId: req.requestId, type: error.constructor.name });
      error = new ApiError(500, 'internal_error', 'The server could not complete your request.');
    }
    res.status(error.status).json({ error: { code: error.code, message: error.message, fields: error.fields } });
  };
}

export function paginated(res, items, page, limit = 30) {
  return res.json({ data: items.slice(0, limit), pagination: { page, hasNext: items.length > limit } });
}
