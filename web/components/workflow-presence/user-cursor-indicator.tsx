'use client'

import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { cn } from '@/lib/utils/index'
import type { UserPresence } from '@/lib/websocket/types'

interface UserCursorIndicatorProps {
  user: UserPresence
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'
  className?: string
}

/**
 * Small avatar indicator showing a user is viewing/editing a node.
 * Used on React Flow nodes to show presence.
 */
export function UserCursorIndicator({
  user,
  position = 'top-right',
  className,
}: UserCursorIndicatorProps) {
  const getInitials = (name: string) => {
    const parts = name.split(' ')
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
    }
    return name.slice(0, 2).toUpperCase()
  }

  const positionClasses = {
    'top-left': '-top-2 -left-2',
    'top-right': '-top-2 -right-2',
    'bottom-left': '-bottom-2 -left-2',
    'bottom-right': '-bottom-2 -right-2',
  }

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <div
            className={cn(
              'absolute z-50 cursor-default',
              positionClasses[position],
              className
            )}
          >
            <Avatar
              className="h-6 w-6 border-2 shadow-xs motion-safe:animate-in motion-safe:zoom-in-50 motion-safe:duration-200"
              style={{ borderColor: user.color }}
            >
              <AvatarImage src={undefined} alt={`${user.userName} avatar`} />
              <AvatarFallback
                style={{ backgroundColor: user.color }}
                className="text-xs font-medium text-white"
              >
                {getInitials(user.userName)}
              </AvatarFallback>
            </Avatar>
          </div>
        </TooltipTrigger>
        <TooltipContent side="top" className="text-xs">
          <span>{user.userName} is viewing</span>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}

interface NodeLockIndicatorProps {
  user: UserPresence
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'
  className?: string
}

/**
 * Indicator showing a user has locked a node for editing.
 * Shows a lock icon with user avatar.
 */
export function NodeLockIndicator({
  user,
  position = 'top-left',
  className,
}: NodeLockIndicatorProps) {
  const getInitials = (name: string) => {
    const parts = name.split(' ')
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
    }
    return name.slice(0, 2).toUpperCase()
  }

  const positionClasses = {
    'top-left': '-top-2 -left-2',
    'top-right': '-top-2 -right-2',
    'bottom-left': '-bottom-2 -left-2',
    'bottom-right': '-bottom-2 -right-2',
  }

  return (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <div
            className={cn(
              'absolute z-50 cursor-not-allowed',
              positionClasses[position],
              className
            )}
          >
            <div className="relative">
              <Avatar
                className="h-6 w-6 border-2 shadow-xs ring-2 ring-(--detail-yellow-border)/50"
                style={{ borderColor: user.color }}
              >
                <AvatarImage src={undefined} alt={user.userName} />
                <AvatarFallback
                  style={{ backgroundColor: user.color }}
                  className="text-xs font-medium text-white"
                >
                  {getInitials(user.userName)}
                </AvatarFallback>
              </Avatar>
              {/* Lock icon overlay */}
              <div className="absolute -bottom-1 -right-1 rounded-full bg-(--detail-yellow-fg) p-0.5">
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  viewBox="0 0 16 16"
                  fill="white"
                  className="h-2.5 w-2.5"
                >
                  <path
                    fillRule="evenodd"
                    d="M8 1a3.5 3.5 0 0 0-3.5 3.5V7A1.5 1.5 0 0 0 3 8.5v5A1.5 1.5 0 0 0 4.5 15h7a1.5 1.5 0 0 0 1.5-1.5v-5A1.5 1.5 0 0 0 11.5 7V4.5A3.5 3.5 0 0 0 8 1Zm2 6V4.5a2 2 0 1 0-4 0V7h4Z"
                    clipRule="evenodd"
                  />
                </svg>
              </div>
            </div>
          </div>
        </TooltipTrigger>
        <TooltipContent side="top" className="text-xs">
          <span>{user.userName} is editing</span>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
