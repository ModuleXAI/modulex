/**
 * One user's failure must not disconnect everyone else.
 *
 * Socket.IO does not await the listeners it invokes, so a rejection inside an
 * `async` handler is an unhandled promise rejection, and Node treats that as
 * fatal. The entire collaboration server exited whenever ANY handler threw.
 *
 * It happened in the ordinary way: a 2-second pool acquire timed out inside
 * `getWorkflow` while one client was joining a room, and the process died —
 *
 *     Error: Connection terminated due to connection timeout
 *         at Database.query → getWorkflow → handleJoinWorkflow
 *
 * — leaving the container "Up (unhealthy)" with no server inside it, which
 * reads as a hang rather than a crash. The canvas simply stopped loading, for
 * everybody, twice.
 *
 * These assert the OUTCOME (the rejection does not escape, the caller is told,
 * the socket stays usable) rather than the presence of a try/catch, so moving
 * the guard cannot pass while the behaviour regresses.
 */
import { describe, expect, it, vi } from 'vitest';

import { guardSocketHandlers } from '../src/utils/guardSocketHandlers.js';

type Listener = (...args: unknown[]) => unknown;

function fakeSocket() {
  const listeners = new Map<string, Listener>();
  const emitted: Array<{ event: string; payload: unknown }> = [];
  const socket = {
    id: 'sock-1',
    data: { userId: 'u1', organizationId: 'o1', currentWorkflowId: 'w1' },
    on(event: string, handler: Listener) {
      listeners.set(event, handler);
      return this;
    },
    emit(event: string, payload: unknown) {
      emitted.push({ event, payload });
      return true;
    },
  };
  return { socket, listeners, emitted };
}

/** Invoke a registered listener the way Socket.IO does — without awaiting it. */
async function fireAndSettle(listener: Listener, ...args: unknown[]) {
  const returned = listener(...args);
  await returned;
  await new Promise((resolve) => setImmediate(resolve));
}

describe('a throwing handler cannot take the server down', () => {
  it('swallows a rejection that would otherwise be unhandled', async () => {
    const { socket, listeners } = fakeSocket();
    guardSocketHandlers(socket as never);

    socket.on('join-workflow', async () => {
      throw new Error('Connection terminated due to connection timeout');
    });

    // The assertion is that this does not reject. An unguarded handler would
    // hand Socket.IO a rejected promise it never looks at.
    await expect(fireAndSettle(listeners.get('join-workflow')!)).resolves.toBeUndefined();
  });

  it('tells the caller instead of failing silently', async () => {
    const { socket, listeners, emitted } = fakeSocket();
    guardSocketHandlers(socket as never);

    socket.on('node:add', async () => {
      throw new Error('boom');
    });
    await fireAndSettle(listeners.get('node:add')!);

    expect(emitted).toHaveLength(1);
    expect(emitted[0].event).toBe('error');
    expect((emitted[0].payload as { code: string }).code).toBe('internal_error');
  });

  it('leaves the socket usable — the next event still runs', async () => {
    const { socket, listeners } = fakeSocket();
    guardSocketHandlers(socket as never);
    const after = vi.fn();

    socket.on('node:add', async () => {
      throw new Error('boom');
    });
    socket.on('node:move', after);

    await fireAndSettle(listeners.get('node:add')!);
    await fireAndSettle(listeners.get('node:move')!, { nodeId: 'n1' });

    expect(after).toHaveBeenCalledOnce();
  });

  it('passes arguments through untouched on the happy path', async () => {
    const { socket, listeners, emitted } = fakeSocket();
    guardSocketHandlers(socket as never);
    const handler = vi.fn();

    socket.on('patch', handler);
    await fireAndSettle(listeners.get('patch')!, { version: 3 }, 'second');

    expect(handler).toHaveBeenCalledWith({ version: 3 }, 'second');
    expect(emitted).toHaveLength(0);
  });

  it('guards a synchronous throw too', async () => {
    const { socket, listeners, emitted } = fakeSocket();
    guardSocketHandlers(socket as never);

    socket.on('get-status', () => {
      throw new Error('sync boom');
    });
    await fireAndSettle(listeners.get('get-status')!);

    expect(emitted[0].event).toBe('error');
  });

  it('covers handlers registered after it, which is why it wraps `on` itself', async () => {
    /**
     * The reason this is not 28 try/catch blocks: the next handler anybody adds
     * would be unprotected, and the failure mode is losing the server for every
     * connected user.
     */
    const { socket, listeners, emitted } = fakeSocket();
    guardSocketHandlers(socket as never);

    socket.on('a-handler-added-later', async () => {
      throw new Error('boom');
    });
    await fireAndSettle(listeners.get('a-handler-added-later')!);

    expect(emitted[0].event).toBe('error');
  });
});
