import type { Socket } from '../types/socket.js';
import { logger } from './logger.js';

/**
 * Make every handler on this socket survive its own failure.
 *
 * Socket.IO does not await the listeners it invokes, so a rejection inside an
 * `async` handler is an unhandled promise rejection — which Node treats as
 * fatal. The whole collaboration server therefore died whenever ANY handler
 * threw, for every connected user, over one user's transient problem.
 *
 * That is not hypothetical. A 2-second pool acquire timed out inside
 * `getWorkflow` while one client was joining a room, and the process exited:
 *
 *     Error: Connection terminated due to connection timeout
 *         at Database.query (src/lib/database.ts:35)
 *         at getWorkflow (src/services/workflowService.ts:261)
 *         at handleJoinWorkflow (src/handlers/workflow.ts:15)
 *
 * The container stayed "Up (unhealthy)" with no server inside it, so from the
 * outside it looked like a hang rather than a crash.
 *
 * Applied by wrapping `socket.on` ONCE rather than by editing each of the
 * ~28 registrations. Enumerating them would leave the next handler anybody adds
 * unprotected, and the failure mode is severe enough that it must not depend on
 * remembering. A handler that wants to report a specific error to its caller
 * still does so itself; this only catches what would otherwise escape.
 */
export function guardSocketHandlers(socket: Socket): void {
  const register = socket.on.bind(socket);

  // The cast is contained here: Socket.IO's typed `on` overloads cannot express
  // "same signature, wrapped", and widening it at this one seam is preferable to
  // loosening the socket type everywhere it is used.
  (socket as unknown as { on: (event: string, handler: (...args: unknown[]) => unknown) => unknown }).on =
    (event: string, handler: (...args: unknown[]) => unknown) =>
      register(event as never, (async (...args: unknown[]) => {
        try {
          await handler(...args);
        } catch (err) {
          logger.error(
            {
              err,
              event,
              socketId: socket.id,
              userId: socket.data?.userId,
              organizationId: socket.data?.organizationId,
              workflowId: socket.data?.currentWorkflowId,
            },
            'Socket handler failed — connection kept, server unaffected',
          );
          // Told to the client that caused it, and to nobody else. A failure
          // here is this socket's problem; the rest of the room is still fine.
          socket.emit('error', {
            code: 'internal_error',
            message: 'That action could not be completed. Please try again.',
          });
        }
      }) as never);
}
