import type { Socket } from '../types/socket.js';
import { logger } from './logger.js';

export type OrganizationRole = 'owner' | 'admin' | 'member';

/**
 * Permission levels for WebSocket events
 *
 * - READ: Any organization member can perform (view, listen, presence)
 * - WRITE: Only admin or owner can perform (modify workflow)
 */
export type PermissionLevel = 'read' | 'write';

/**
 * Check if user has required permission level
 */
export function hasPermission(socket: Socket, level: PermissionLevel): boolean {
  const role = socket.data.organizationRole;

  if (level === 'read') {
    // Any member can read
    return ['owner', 'admin', 'member'].includes(role);
  }

  if (level === 'write') {
    // Only admin or owner can write
    return ['owner', 'admin'].includes(role);
  }

  return false;
}

/**
 * Check write permission and emit error if denied
 * Returns true if allowed, false if denied
 */
export function checkWritePermission(socket: Socket): boolean {
  if (!hasPermission(socket, 'write')) {
    logger.warn({
      userId: socket.data.userId,
      organizationId: socket.data.organizationId,
      role: socket.data.organizationRole,
    }, 'Write permission denied');

    socket.emit('error', {
      code: 'permission_denied',
      message: 'Admin or owner role required for this operation',
    });

    return false;
  }

  return true;
}

/**
 * Check if user is organization owner
 */
export function isOwner(socket: Socket): boolean {
  return socket.data.organizationRole === 'owner';
}

/**
 * Check if user is admin or owner
 */
export function isAdminOrOwner(socket: Socket): boolean {
  return ['owner', 'admin'].includes(socket.data.organizationRole);
}

/**
 * Permission requirements for each event type
 */
export const EVENT_PERMISSIONS: Record<string, PermissionLevel> = {
  // Read operations - any member
  'join-workflow': 'read',
  'leave-workflow': 'read',
  'cursor': 'read',
  'get-status': 'read',
  'get-org-users': 'read',

  // Write operations - admin/owner only
  'workflow:create': 'write',
  'node:add': 'write',
  'node:delete': 'write',
  'node:update': 'write',
  'node:move': 'write',
  'nodes:move': 'write',
  'node:duplicate': 'write',
  'node:toggle-enabled': 'write',
  'edge:connect': 'write',
  'edge:disconnect': 'write',
  'input-params:update': 'write',
  'workflow:metadata-update': 'write',
  'batch': 'write',
  'patch': 'write',
  'lock': 'write',
  'unlock': 'write',
};
