'use client'

import * as AvatarPrimitive from '@radix-ui/react-avatar'
import { cva, type VariantProps } from 'class-variance-authority'
import * as React from 'react'

import { cn } from '@/lib/utils/index'

/**
 * Sharp avatar ramp (§5.17, approved ruling #21): rounded-rects on the
 * size↔radius ramp 16/4 · 20/6 · 24/8 · 32/10 · 56/16 — proportionally
 * rounder when small. The fallback type token scales with the box.
 * Consumers may still override the box via className (twMerge wins).
 */
const avatarVariants = cva('relative flex shrink-0 overflow-hidden', {
  variants: {
    size: {
      xs: 'h-4 w-4 rounded-xs text-2xs font-medium',
      sm: 'h-5 w-5 rounded-sm text-xs font-medium',
      md: 'h-6 w-6 rounded-md text-sm font-semibold',
      lg: 'h-8 w-8 rounded-lg text-base font-semibold',
      xl: 'h-14 w-14 rounded-2xl text-2xl font-semibold'
    }
  },
  defaultVariants: {
    size: 'md'
  }
})

const Avatar = React.forwardRef<
  React.ElementRef<typeof AvatarPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof AvatarPrimitive.Root> &
    VariantProps<typeof avatarVariants>
>(({ className, size, ...props }, ref) => (
  <AvatarPrimitive.Root
    ref={ref}
    className={cn(avatarVariants({ size }), className)}
    {...props}
  />
))
Avatar.displayName = AvatarPrimitive.Root.displayName

const AvatarImage = React.forwardRef<
  React.ElementRef<typeof AvatarPrimitive.Image>,
  React.ComponentPropsWithoutRef<typeof AvatarPrimitive.Image>
>(({ className, ...props }, ref) => (
  <AvatarPrimitive.Image
    ref={ref}
    className={cn('aspect-square h-full w-full', className)}
    {...props}
  />
))
AvatarImage.displayName = AvatarPrimitive.Image.displayName

const AvatarFallback = React.forwardRef<
  React.ElementRef<typeof AvatarPrimitive.Fallback>,
  React.ComponentPropsWithoutRef<typeof AvatarPrimitive.Fallback>
>(({ className, ...props }, ref) => (
  <AvatarPrimitive.Fallback
    ref={ref}
    className={cn(
      // fill-2 well + fill-3 hairline, tier-2 initials (the identity
      // gradient is retired per ruling #21)
      'relative flex h-full w-full items-center justify-center rounded-[inherit] bg-fill-2 uppercase text-(--text-secondary) before:inside-border before:border-fill-3',
      className
    )}
    {...props}
  />
))
AvatarFallback.displayName = AvatarPrimitive.Fallback.displayName

export { Avatar, AvatarFallback, AvatarImage, avatarVariants }
