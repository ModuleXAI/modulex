// Modified for the self-hosted version of ModuleX.
'use client'

import { DropdownMenuItem } from '@/components/ui/dropdown-menu'
import Link from 'next/link'

import { BookOpen, KeyRound, ShieldCheck } from 'lucide-react'

const guides = [
  { name: 'Getting started', href: '/guide#start', icon: <BookOpen size={12} /> },
  { name: 'Credentials', href: '/guide#credentials', icon: <KeyRound size={12} /> },
  { name: 'Privacy', href: '/guide#privacy', icon: <ShieldCheck size={12} /> },
]

export function ExternalLinkItems() {
  return (
    <>
      {guides.map(link => (
        <DropdownMenuItem key={link.name} asChild>
          <Link
            href={link.href}
            target="_blank"
            rel="noopener noreferrer"
            className="user-footer-menu-item"
          >
            <span className="inline-flex w-3 h-3 shrink-0 items-center justify-center">{link.icon}</span>
            <span className="user-footer-menu-label">{link.name}</span>
          </Link>
        </DropdownMenuItem>
      ))}
    </>
  )
}
