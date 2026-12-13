'use client'

import { memo, useMemo } from 'react'
import { useViewport } from '@xyflow/react'
import type { RemoteCursor } from '@/stores/workflow-sync-store'
import type { UserPresence } from '@/lib/websocket/types'
import { cn } from '@/lib/utils'

interface RemoteCursorsProps {
  cursors: Map<string, RemoteCursor>
  /** Users list to check idle state */
  users?: UserPresence[]
}

/**
 * Renders remote user cursors on the workflow canvas.
 * Each cursor shows a pointer icon with the user's name and color.
 *
 * Uses viewport transform to position cursors correctly within the ReactFlow container.
 */
export const RemoteCursors = memo(function RemoteCursors({
  cursors,
  users = [],
}: RemoteCursorsProps) {
  // Get viewport state (pan x/y and zoom)
  const { x: viewportX, y: viewportY, zoom } = useViewport()

  // Create a map of userId -> isIdle for quick lookup
  const userIdleMap = useMemo(() => {
    const map = new Map<string, boolean>()
    users.forEach((user) => {
      map.set(user.userId, user.isIdle)
    })
    return map
  }, [users])

  // Convert Map to array for rendering
  const cursorArray = useMemo(() => Array.from(cursors.values()), [cursors])

  if (cursorArray.length === 0) {
    return null
  }

  return (
    <div className="pointer-events-none absolute inset-0 z-50 overflow-hidden">
      {cursorArray.map((cursor) => {
        // Convert flow coordinates to container-relative coordinates
        // Formula: screenX = flowX * zoom + viewportX
        const screenX = cursor.x * zoom + viewportX
        const screenY = cursor.y * zoom + viewportY
        const isIdle = userIdleMap.get(cursor.userId) ?? false

        return (
          <RemoteCursorPointer
            key={cursor.userId}
            cursor={cursor}
            x={screenX}
            y={screenY}
            isIdle={isIdle}
          />
        )
      })}
    </div>
  )
})

interface RemoteCursorPointerProps {
  cursor: RemoteCursor
  x: number
  y: number
  isIdle?: boolean
}

/**
 * Single cursor pointer with SVG icon and name label
 */
const RemoteCursorPointer = memo(function RemoteCursorPointer({
  cursor,
  x,
  y,
  isIdle = false,
}: RemoteCursorPointerProps) {
  const getInitials = (name: string) => {
    const parts = name.split(' ')
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
    }
    return name.slice(0, 2).toUpperCase()
  }

  return (
    <div
      className={cn('absolute transition-[transform,opacity] duration-75 ease-out', isIdle && 'opacity-40')}
      style={{
        transform: `translate(${x}px, ${y}px)`,
        willChange: 'transform',
      }}
    >
      {/* Cursor pointer SVG */}
      <svg
        width="24"
        height="24"
        viewBox="0 0 24 24"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="drop-shadow-md"
      >
        {/* Cursor pointer shape */}
        <path
          d="M5.5 3.21V20.8C5.5 21.39 6.22 21.67 6.62 21.22L10.56 16.83C10.7741 16.5914 11.0835 16.4546 11.41 16.455H18.5C19.1 16.455 19.38 15.735 18.93 15.335L6.3 3.235C5.85 2.835 5.5 3.165 5.5 3.21Z"
          fill={cursor.color}
          stroke="white"
          strokeWidth="1"
        />
      </svg>

      {/* Name label */}
      <div
        className="absolute left-5 top-5 flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium text-white shadow-md"
        style={{ backgroundColor: cursor.color }}
      >
        <span className="font-semibold">{getInitials(cursor.userName)}</span>
        <span className="max-w-[80px] truncate opacity-90">{cursor.userName.split(' ')[0]}</span>
        {isIdle && <span className="ml-0.5">zzz</span>}
      </div>
    </div>
  )
})
