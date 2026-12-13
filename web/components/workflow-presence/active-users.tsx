'use client'

import { useMemo } from 'react'
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar'
import { Button } from '@/components/ui/button'
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import { cn } from '@/lib/utils/index'
import { useWorkflowResponsive } from '@/hooks/use-workflow-responsive'
import type { UserPresence } from '@/lib/websocket/types'
import { Eye, EyeOff } from 'lucide-react'

interface ActiveUsersProps {
  users: UserPresence[]
  currentUserId: string | null
  /** Current user's email for matching (since Clerk ID differs from backend ID) */
  currentUserEmail?: string | null
  maxVisible?: number
  className?: string
  /** Display users vertically (for canvas overlay) */
  vertical?: boolean
  /** Callback when a user avatar is clicked */
  onUserClick?: (user: UserPresence) => void
  /** Currently followed user ID */
  followingUserId?: string | null
  /** Callback when follow/unfollow is toggled */
  onFollowUser?: (userId: string | null) => void
  /** Whether to show idle users separately */
  separateIdleUsers?: boolean
}

/**
 * Displays avatars of active users in the workflow.
 * Shows a stacked view with popover showing user name on click.
 */
export function ActiveUsers({
  users,
  currentUserId,
  currentUserEmail,
  maxVisible = 3,
  className,
  vertical = false,
  onUserClick,
  followingUserId,
  onFollowUser,
  separateIdleUsers = true,
}: ActiveUsersProps) {
  const { isMobile } = useWorkflowResponsive()

  // Filter out current user - use email comparison since Clerk ID differs from backend ID
  const otherUsers = users.filter((user) => {
    // Primary: match by email (most reliable)
    if (currentUserEmail && user.email) {
      return user.email.toLowerCase() !== currentUserEmail.toLowerCase()
    }
    // Fallback: match by userId
    return user.userId !== currentUserId
  })

  // Separate active and idle users
  const { activeUsers, idleUsers } = useMemo(() => {
    if (!separateIdleUsers) {
      return { activeUsers: otherUsers, idleUsers: [] }
    }
    return {
      activeUsers: otherUsers.filter((u) => !u.isIdle),
      idleUsers: otherUsers.filter((u) => u.isIdle),
    }
  }, [otherUsers, separateIdleUsers])

  if (otherUsers.length === 0) {
    return null
  }

  const visibleUsers = activeUsers.slice(0, maxVisible)
  const remainingActiveCount = Math.max(0, activeUsers.length - maxVisible)

  const getInitials = (name?: string | null) => {
    if (!name) return '??'
    const parts = name.split(' ')
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
    }
    return name.slice(0, 2).toUpperCase()
  }

  // Vertical layout for canvas overlay (bottom-left)
  if (vertical) {
    return (
      <div className={cn('flex flex-col-reverse items-center', isMobile ? 'gap-0.5' : 'gap-1', className)}>
        {/* Idle users indicator at the top */}
        {idleUsers.length > 0 && (
          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label={`Show ${idleUsers.length} away ${idleUsers.length === 1 ? 'user' : 'users'}`}
                className="group rounded-full"
              >
                <Avatar className={cn(
                  "cursor-pointer opacity-50 shadow-xs ring-1 ring-background transition-transform hover:scale-110 group-focus-visible:scale-110",
                  isMobile ? "h-5 w-5" : "h-6 w-6"
                )}>
                  <AvatarFallback className={cn("bg-muted font-medium", isMobile ? "text-xs" : "text-xs")}>
                    +{idleUsers.length}
                  </AvatarFallback>
                </Avatar>
              </button>
            </PopoverTrigger>
            <PopoverContent side="right" className="w-auto p-2">
              <div className="flex flex-col gap-1">
                <span className="font-medium text-muted-foreground">
                  {idleUsers.length} away
                </span>
                <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
                  {idleUsers.map((user) => (
                    <span key={user.userId}>{user.userName}</span>
                  ))}
                </div>
              </div>
            </PopoverContent>
          </Popover>
        )}

        {/* Remaining active count */}
        {remainingActiveCount > 0 && (
          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label={`Show ${remainingActiveCount} more ${remainingActiveCount === 1 ? 'user' : 'users'}`}
                className="group rounded-full"
              >
                <Avatar className={cn(
                  "cursor-pointer shadow-xs ring-1 ring-background transition-transform hover:scale-110 group-focus-visible:scale-110",
                  isMobile ? "h-5 w-5" : "h-6 w-6"
                )}>
                  <AvatarFallback className={cn("bg-muted font-medium", isMobile ? "text-xs" : "text-xs")}>
                    +{remainingActiveCount}
                  </AvatarFallback>
                </Avatar>
              </button>
            </PopoverTrigger>
            <PopoverContent side="right" className="w-auto p-2">
              <div className="flex flex-col gap-1">
                <span className="font-medium">
                  {remainingActiveCount} more user{remainingActiveCount > 1 ? 's' : ''}
                </span>
                <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
                  {activeUsers.slice(maxVisible).map((user) => (
                    <span key={user.userId}>{user.userName}</span>
                  ))}
                </div>
              </div>
            </PopoverContent>
          </Popover>
        )}

        {/* Visible users (reversed order so first user is at bottom) */}
        {[...visibleUsers].reverse().map((user) => (
          <Popover key={user.userId}>
            <PopoverTrigger asChild>
              <button
                type="button"
                onClick={() => onUserClick?.(user)}
                aria-label={user.userName}
                className={cn(
                  'group rounded-full',
                  followingUserId === user.userId && 'motion-safe:animate-pulse'
                )}
              >
                <Avatar
                  className={cn(
                    'cursor-pointer shadow-xs transition-transform hover:scale-110 group-focus-visible:scale-110',
                    isMobile ? 'h-5 w-5' : 'h-7 w-7',
                    followingUserId === user.userId
                      ? 'ring-2 ring-primary ring-offset-1 ring-offset-background'
                      : 'ring-1 ring-background'
                  )}
                  style={{ backgroundColor: user.color }}
                >
                  <AvatarImage src={undefined} alt={user.userName} />
                  <AvatarFallback
                    style={{ backgroundColor: user.color }}
                    className={cn("font-medium text-white", isMobile ? "text-xs" : "text-xs")}
                  >
                    {getInitials(user.userName)}
                  </AvatarFallback>
                </Avatar>
              </button>
            </PopoverTrigger>
            <PopoverContent side="right" className="w-auto p-2">
              <div className="flex flex-col gap-1.5">
                <div className="flex flex-col gap-0.5">
                  <span className="text-sm font-medium">{user.userName}</span>
                  <span className="text-xs text-muted-foreground">
                    {user.email}
                  </span>
                </div>
                {onFollowUser && (
                  <Button
                    size="sm"
                    variant={followingUserId === user.userId ? 'secondary' : 'outline'}
                    className="h-6 text-xs gap-1"
                    onClick={(e) => {
                      e.stopPropagation()
                      onFollowUser(followingUserId === user.userId ? null : user.userId)
                    }}
                  >
                    {followingUserId === user.userId ? (
                      <>
                        <EyeOff size={14} strokeWidth={1.5} />
                        Unfollow
                      </>
                    ) : (
                      <>
                        <Eye size={14} strokeWidth={1.5} />
                        Follow
                      </>
                    )}
                  </Button>
                )}
              </div>
            </PopoverContent>
          </Popover>
        ))}
      </div>
    )
  }

  // Horizontal layout (default - builder top bar): 28px rounded-[7px] chips
  // overlapping 4px per Figma 2:330. Chip colors stay data-driven
  // (user.color) — the mock's fixed pastel palette isn't derivable from
  // presence data. Same popover + follow behavior as the vertical variant.
  return (
    <div className={cn('flex items-center -space-x-1', className)}>
      {visibleUsers.map((user, index) => (
        <Popover key={user.userId}>
          <PopoverTrigger asChild>
            <button
              type="button"
              onClick={() => onUserClick?.(user)}
              aria-label={user.userName}
              style={{ zIndex: visibleUsers.length - index }}
              className={cn(
                'group relative rounded-[7px]',
                followingUserId === user.userId && 'motion-safe:animate-pulse'
              )}
            >
              <Avatar
                className={cn(
                  'h-7 w-7 rounded-[7px] cursor-pointer transition-transform hover:scale-105 group-focus-visible:scale-105',
                  followingUserId === user.userId &&
                    'ring-2 ring-primary ring-offset-1 ring-offset-(--topbar-bg)'
                )}
                style={{ backgroundColor: user.color }}
              >
                <AvatarImage src={undefined} alt={user.userName} />
                <AvatarFallback
                  style={{ backgroundColor: user.color }}
                  className="rounded-[7px] text-xs font-medium text-white"
                >
                  {getInitials(user.userName)}
                </AvatarFallback>
              </Avatar>
            </button>
          </PopoverTrigger>
          <PopoverContent side="bottom" align="end" className="w-auto p-2">
            <div className="flex flex-col gap-1.5">
              <div className="flex flex-col gap-0.5">
                <span className="text-sm font-medium">{user.userName}</span>
                <span className="text-xs text-muted-foreground">
                  {user.email}
                </span>
                {user.cursor?.nodeId && (
                  <span className="text-xs text-muted-foreground">
                    Viewing: {user.cursor.nodeId}
                  </span>
                )}
              </div>
              {onFollowUser && (
                <Button
                  size="sm"
                  variant={followingUserId === user.userId ? 'secondary' : 'outline'}
                  className="h-6 text-xs gap-1"
                  onClick={(e) => {
                    e.stopPropagation()
                    onFollowUser(followingUserId === user.userId ? null : user.userId)
                  }}
                >
                  {followingUserId === user.userId ? (
                    <>
                      <EyeOff size={14} strokeWidth={1.5} />
                      Unfollow
                    </>
                  ) : (
                    <>
                      <Eye size={14} strokeWidth={1.5} />
                      Follow
                    </>
                  )}
                </Button>
              )}
            </div>
          </PopoverContent>
        </Popover>
      ))}

      {remainingActiveCount > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`Show ${remainingActiveCount} more ${remainingActiveCount === 1 ? 'user' : 'users'}`}
              className="group relative rounded-[7px]"
            >
              <Avatar className="h-7 w-7 rounded-[7px] cursor-pointer transition-transform hover:scale-105 group-focus-visible:scale-105">
                <AvatarFallback className="rounded-[7px] bg-muted text-xs font-medium">
                  +{remainingActiveCount}
                </AvatarFallback>
              </Avatar>
            </button>
          </PopoverTrigger>
          <PopoverContent side="bottom" align="end" className="w-auto p-2">
            <div className="flex flex-col gap-1">
              <span className="font-medium">
                {remainingActiveCount} more user{remainingActiveCount > 1 ? 's' : ''}
              </span>
              <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
                {activeUsers.slice(maxVisible).map((user) => (
                  <span key={user.userId}>{user.userName}</span>
                ))}
              </div>
            </div>
          </PopoverContent>
        </Popover>
      )}

      {idleUsers.length > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`Show ${idleUsers.length} away ${idleUsers.length === 1 ? 'user' : 'users'}`}
              className="group relative rounded-[7px]"
            >
              <Avatar className="h-7 w-7 rounded-[7px] cursor-pointer opacity-50 transition-transform hover:scale-105 group-focus-visible:scale-105">
                <AvatarFallback className="rounded-[7px] bg-muted text-xs font-medium">
                  +{idleUsers.length}
                </AvatarFallback>
              </Avatar>
            </button>
          </PopoverTrigger>
          <PopoverContent side="bottom" align="end" className="w-auto p-2">
            <div className="flex flex-col gap-1">
              <span className="font-medium text-muted-foreground">
                {idleUsers.length} away
              </span>
              <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
                {idleUsers.map((user) => (
                  <span key={user.userId}>{user.userName}</span>
                ))}
              </div>
            </div>
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
}
