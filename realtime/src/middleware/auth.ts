import type { Socket } from '../types/socket.js';
import { createHash } from 'node:crypto';
import { config } from '../config/index.js';
import { checkOrgMembership } from '../services/orgMembership.js';

const USER_COLORS = [
  '#3B82F6', '#10B981', '#F59E0B', '#EF4444',
  '#8B5CF6', '#EC4899', '#06B6D4', '#F97316',
];

let colorIndex = 0;
function getNextColor(): string {
  const color = USER_COLORS[colorIndex % USER_COLORS.length];
  colorIndex++;
  return color;
}

export async function authMiddleware(
  socket: Socket, next: (err?: Error) => void,
): Promise<void> {
  const { organizationId } = socket.handshake.auth;
  const { cookie, origin } = socket.handshake.headers;
  const session = cookie?.match(/(?:^|;\s*)mx_session=(mx_session_[a-zA-Z0-9_-]{43})(?:;|$)/)?.[1];
  if (origin !== config.FRONTEND_URL || !session ||
      typeof organizationId !== 'string' || !/^[a-f0-9-]{36}$/i.test(organizationId)) {
    return next(new Error('Authentication required'));
  }
  const digest = createHash('sha256').update(session).digest('hex');
  const current = () => checkOrgMembership(digest, organizationId).catch(() => null);
  const membership = await current();
  if (!membership) return next(new Error('Access denied'));

  socket.data.userId = membership.userId;
  socket.data.email = membership.email;
  socket.data.userName = membership.username || membership.email.split('@')[0];
  socket.data.organizationId = organizationId;
  socket.data.organizationRole = membership.role;
  socket.data.color = getNextColor();
  socket.data.currentWorkflowId = null;
  socket.join(`user:${membership.userId}`);
  socket.join(`org:${organizationId}`);

  const valid = async () => {
    const active = await current();
    return active?.userId === membership.userId && active.role === membership.role;
  };
  socket.use(async (_packet, accept) => {
    if (await valid()) accept();
    else socket.disconnect(true);
  });
  const watcher = setInterval(async () => {
    if (!(await valid())) socket.disconnect(true);
  }, 5000);
  watcher.unref();
  socket.once('disconnect', () => clearInterval(watcher));
  next();
}
