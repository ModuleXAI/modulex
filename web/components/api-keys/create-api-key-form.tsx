'use client'

import { useState, useEffect } from 'react'
import { Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { createApiKey } from '@/lib/api/api-keys'
import { track } from '@/lib/analytics'
import { organizationsAPI, type Organization } from '@/lib/api/organizations'
import type { CreateApiKeyResponse } from '@/types/api-keys'
import { toast } from 'sonner'

interface CreateApiKeyFormProps {
  onSuccess: (response: CreateApiKeyResponse) => void
  onCancel: () => void
  cancelLabel?: string
}

export function CreateApiKeyForm({
  onSuccess,
  onCancel,
  cancelLabel = 'Cancel',
}: CreateApiKeyFormProps) {
  const [name, setName] = useState('')
  const [organizationId, setOrganizationId] = useState<string>('')
  const [expiresAt, setExpiresAt] = useState('')
  const [rateLimit, setRateLimit] = useState('60')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [organizations, setOrganizations] = useState<Organization[]>([])
  const [loadingOrgs, setLoadingOrgs] = useState(true)

  useEffect(() => {
    let cancelled = false

    const loadOrganizations = async () => {
      try {
        const { organizations: orgs } = await organizationsAPI.fetchMyOrganizations()
        if (!cancelled) setOrganizations(orgs)
      } catch {
        // The personal-key option remains available when organizations cannot load.
      } finally {
        if (!cancelled) setLoadingOrgs(false)
      }
    }

    void loadOrganizations()
    return () => {
      cancelled = true
    }
  }, [])

  const clampRateLimit = (value: string) => {
    const parsed = parseInt(value, 10)
    if (Number.isNaN(parsed)) return 60
    return Math.min(1000, Math.max(1, parsed))
  }

  const handleSubmit = async () => {
    if (!name.trim()) {
      toast.error('Please enter a name for your API key')
      return
    }

    setIsSubmitting(true)
    try {
      const data: {
        name: string
        organization_id?: string
        expires_at?: string
        rate_limit_per_minute?: number
      } = { name: name.trim() }

      if (organizationId && organizationId !== 'none') {
        data.organization_id = organizationId
      }
      if (expiresAt) {
        data.expires_at = new Date(expiresAt).toISOString()
      }
      const rateLimitValue = clampRateLimit(rateLimit)
      if (rateLimitValue !== 60) {
        data.rate_limit_per_minute = rateLimitValue
      }

      const response = await createApiKey(data)
      track('api_key_created')
      onSuccess(response)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to create API key')
    } finally {
      setIsSubmitting(false)
    }
  }

  const getMinDate = () => {
    const tomorrow = new Date()
    tomorrow.setDate(tomorrow.getDate() + 1)
    return tomorrow.toISOString().split('T')[0]
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        handleSubmit()
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div
        data-api-keys-region="body"
        className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain py-3"
      >
        {/* Name */}
        <div className="flex flex-col gap-2">
          <Label htmlFor="name" className="text-xs font-medium">
            Name <span className="text-destructive" aria-hidden="true">*</span>
          </Label>
          <Input
            id="name"
            name="apiKeyName"
            required
            autoComplete="off"
            spellCheck={false}
            placeholder="e.g. Production Server, CI/CD Pipeline"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="h-8 text-xs placeholder:text-xs"
            autoFocus
          />
          <p className="text-xs text-muted-foreground">
            A descriptive name to identify this key
          </p>
        </div>

        {/* Organization */}
        <div className="flex flex-col gap-2">
          <Label htmlFor="api-key-organization" className="text-xs font-medium">
            Organization
            <span className="ml-1.5 text-muted-foreground font-normal">(optional)</span>
          </Label>
          <Select value={organizationId} onValueChange={setOrganizationId}>
            <SelectTrigger id="api-key-organization" className="h-8 text-xs">
              <SelectValue placeholder="Select an organization" />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="none" className="text-xs">
                  None (personal key)
                </SelectItem>
                {organizations.map((org) => (
                  <SelectItem key={org.id} value={org.id} className="text-xs">
                    {org.name}
                  </SelectItem>
                ))}
              </SelectGroup>
              {loadingOrgs ? (
                <div
                  className="flex items-center justify-center py-3"
                  role="status"
                  aria-label="Loading organizations"
                >
                  <Loader2
                    size={16}
                    strokeWidth={1.5}
                    className="motion-safe:animate-spin text-muted-foreground"
                    aria-hidden="true"
                  />
                </div>
              ) : null}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">
            Scope this key to a specific organization
          </p>
        </div>

        {/* Expiration and Rate limit row */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {/* Expiration */}
          <div className="flex flex-col gap-2">
            <Label htmlFor="api-key-expires-at" className="text-xs font-medium">
              Expiration
              <span className="ml-1.5 text-muted-foreground font-normal">(optional)</span>
            </Label>
            <Input
              id="api-key-expires-at"
              type="date"
              name="expiresAt"
              value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)}
              min={getMinDate()}
              className="h-8 text-xs"
            />
            <p className="text-xs text-muted-foreground">
              Leave empty for no expiration
            </p>
          </div>

          {/* Rate limit */}
          <div className="flex flex-col gap-2">
            <Label htmlFor="api-key-rate-limit" className="text-xs font-medium">
              Rate limit
            </Label>
            <div className="relative">
              <Input
                id="api-key-rate-limit"
                type="number"
                name="rateLimit"
                inputMode="numeric"
                value={rateLimit}
                onChange={(e) => setRateLimit(e.target.value)}
                onBlur={() => setRateLimit(String(clampRateLimit(rateLimit)))}
                min={1}
                max={1000}
                className="h-8 pr-16 text-xs"
              />
              <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">
                req/min
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              Maximum requests per minute
            </p>
          </div>
        </div>
      </div>

      <div
        data-api-keys-region="footer"
        className="flex shrink-0 justify-end gap-2 border-t border-fill-2 pt-3"
      >
        <Button
          type="button"
          variant="outline"
          onClick={onCancel}
          disabled={isSubmitting}
          className="h-8 px-3 text-xs"
        >
          {cancelLabel}
        </Button>
        <Button
          type="submit"
          disabled={!name.trim() || isSubmitting}
          className="h-8 px-4 text-xs"
        >
          {isSubmitting ? (
            <>
              <Loader2
                size={16}
                strokeWidth={1.5}
                className="mr-2 motion-safe:animate-spin"
                aria-hidden="true"
              />
              Creating…
            </>
          ) : (
            'Create API key'
          )}
        </Button>
      </div>
    </form>
  )
}
