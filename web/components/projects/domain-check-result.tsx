// Modified for the self-hosted version of ModuleX.
'use client'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { CustomDomainCheck } from '@/types/projects'

/**
 * What the last DNS check saw, replacing the record instructions once one has
 * run — it is the same records plus the answer.
 *
 * A check that does not pass is NOT a failure: an admin presses Verify
 * repeatedly while DNS propagates, and the project stays exactly where it was.
 * So this reads as "not yet", never as an error, and the copy never sounds
 * final.
 *
 * `ok` comes from the response and is never recomputed here. Some providers
 * return the TXT token lowercased while the expected value is uppercase hex, so
 * a literal comparison in the UI would contradict a server that compares
 * case-insensitively.
 */
export function DomainCheckResult({ check }: { check: CustomDomainCheck }) {
  return (
    <div className="space-y-2 rounded-lg bg-fill-3 p-3">
      <p className="text-xs text-(--text-secondary)">
        {check.ok
          ? 'Both DNS records match. Your administrator manages HTTPS and activation.'
          : 'Publish or correct the records below, then press Verify again.'}
      </p>

      {check.records.map(record => (
        <div key={`${record.record_type}-${record.name}`} className="space-y-1">
          <div className="flex items-center gap-2">
            <Badge
              variant="outline"
              className={cn(
                'font-mono',
                !record.ok && 'border-(--status-warning-br) text-(--status-warning-1)'
              )}
            >
              {record.record_type}
            </Badge>
            <span className="min-w-0 flex-1 truncate font-mono text-xs">{record.name}</span>
            <span className="shrink-0 text-xs text-(--text-tier-3)">
              {record.ok ? 'Found' : 'Not matching'}
            </span>
          </div>

          {/* The entire value of the check. Each way of failing has its own
              sentence carrying a concrete next action — apex, proxied, CNAME
              elsewhere, nothing published. A generic message is useless here,
              because in every one of those cases the admin is looking at a DNS
              panel that already looks correct to them. */}
          {!record.ok && record.detail && (
            <p className="pl-1 text-xs text-(--text-secondary)">{record.detail}</p>
          )}
        </div>
      ))}
    </div>
  )
}
