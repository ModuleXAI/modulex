// Modified for the self-hosted version of ModuleX.
import {
  CalendarCheck,
  ChartLine,
  Database,
  GitBranch,
  PenLine,
  type LucideIcon,
} from 'lucide-react'
import {
  ASSISTANT_STARTERS,
  pickStarters,
  type AssistantStarter,
} from '@/components/assistant/assistant-starters'
import type { NodeCategory } from '@/lib/node-colors'

export type OnboardingStepId =
  | 'welcome'
  | 'integrations'
  | 'showcase'
  | 'starter'
  | 'credentials'

export const ONBOARDING_STEPS: readonly OnboardingStepId[] = [
  'welcome',
  'integrations',
  'showcase',
  'starter',
  'credentials',
] as const

export type SegmentId =
  | 'research'
  | 'content'
  | 'data_ops'
  | 'dev'
  | 'personal'

export interface OnboardingSegment {
  id: SegmentId
  label: string
  example: string
  icon: LucideIcon
  /** Slugs must exist in ASSISTANT_STARTERS — resolved by startersForSegment. */
  starterSlugs: string[]
  /**
   * Curated integrations shown on the segment's integrations-preview step.
   * Every slug must resolve through ASSISTANT_STARTERS (the verified
   * slug→logo pool) — integrationsForSegment silently drops stale ones.
   */
  integrationSlugs: string[]
}

export const ONBOARDING_SEGMENTS: OnboardingSegment[] = [
  {
    id: 'research',
    label: 'Research & analysis',
    example: 'Pull metrics, analyze trends, draft reports',
    icon: ChartLine,
    starterSlugs: ['google_analytics', 'typeform', 'notion'],
    integrationSlugs: [
      'google_analytics',
      'typeform',
      'notion',
      'google_sheets',
      'google_forms',
      'airtable',
      'google_docs',
      'slack',
      'salesforce',
      'hubspot',
      'linkedin',
      'google_drive',
    ],
  },
  {
    id: 'content',
    label: 'Content & communication',
    example: 'Draft emails, posts, and docs from context',
    icon: PenLine,
    starterSlugs: ['gmail', 'linkedin', 'google_docs'],
    integrationSlugs: [
      'gmail',
      'google_docs',
      'linkedin',
      'notion',
      'slack',
      'telegram',
      'microsoft_outlook',
      'microsoft_teams',
      'intercom',
      'google_drive',
      'elevenlabs',
      'typeform',
    ],
  },
  {
    id: 'data_ops',
    label: 'Data & operations',
    example: 'Sync rows, orders, and records across tools',
    icon: Database,
    starterSlugs: ['shopify', 'airtable', 'supabase'],
    integrationSlugs: [
      'shopify',
      'airtable',
      'supabase',
      'google_sheets',
      'square',
      'salesforce',
      'hubspot',
      'pipedrive',
      'monday',
      'docusign',
      'twilio',
      'zoom',
    ],
  },
  {
    id: 'dev',
    label: 'Dev & DevOps',
    example: 'Triage issues, PRs, and incidents automatically',
    icon: GitBranch,
    starterSlugs: ['github', 'linear', 'sentry'],
    integrationSlugs: [
      'github',
      'linear',
      'sentry',
      'jira',
      'slack',
      'pagerduty',
      'supabase',
      'clickup',
      'microsoft_teams',
      'notion',
      'telegram',
      'monday',
    ],
  },
  {
    id: 'personal',
    label: 'Personal productivity',
    example: 'Plan your day, chase follow-ups, book time',
    icon: CalendarCheck,
    starterSlugs: ['google_calendar', 'google_tasks', 'calendly'],
    integrationSlugs: [
      'google_calendar',
      'google_tasks',
      'calendly',
      'gmail',
      'google_meet',
      'zoom',
      'notion',
      'slack',
      'google_drive',
      'clickup',
      'monday',
      'microsoft_outlook',
    ],
  },
]

/** Diverse popular set for the "Just exploring" (null-segment) path. */
const DEFAULT_INTEGRATION_SLUGS = [
  'slack',
  'gmail',
  'notion',
  'github',
  'google_calendar',
  'shopify',
  'airtable',
  'linear',
  'hubspot',
  'zoom',
  'google_sheets',
  'salesforce',
]

/** Display names that a naive snake_case → Title Case derivation gets wrong. */
const INTEGRATION_NAME_EXCEPTIONS: Record<string, string> = {
  github: 'GitHub',
  linkedin: 'LinkedIn',
  hubspot: 'HubSpot',
  clickup: 'ClickUp',
  pagerduty: 'PagerDuty',
  docusign: 'DocuSign',
  elevenlabs: 'ElevenLabs',
  monday: 'Monday.com',
}

function integrationName(slug: string): string {
  return (
    INTEGRATION_NAME_EXCEPTIONS[slug] ??
    slug
      .split('_')
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(' ')
  )
}

export interface OnboardingIntegration {
  slug: string
  /** Verbatim Iconify name — renders through ToolLogo. */
  logo: string
  name: string
}

/**
 * Resolves a segment's curated integration list against the verified
 * slug→logo pool (ASSISTANT_STARTERS). Stale slugs drop out silently; the
 * result is deterministic (safe during render, unlike startersForSegment).
 */
export function integrationsForSegment(
  segment: SegmentId | null
): OnboardingIntegration[] {
  const slugs = segment
    ? (ONBOARDING_SEGMENTS.find((s) => s.id === segment)?.integrationSlugs ??
      DEFAULT_INTEGRATION_SLUGS)
    : DEFAULT_INTEGRATION_SLUGS
  return slugs.flatMap((slug) => {
    const starter = ASSISTANT_STARTERS.find((s) => s.slug === slug)
    return starter
      ? [{ slug, logo: starter.logo, name: integrationName(slug) }]
      : []
  })
}

/**
 * Resolves a segment's starter prompts against the real starter pool. Falls
 * back to a family-diverse random pick when the segment is null ("Just
 * exploring") or a mapping went stale. Uses Math.random via pickStarters, so
 * call it client-side after mount only (hydration rule — see pickStarters).
 */
export function startersForSegment(
  segment: SegmentId | null
): AssistantStarter[] {
  if (segment) {
    const slugs =
      ONBOARDING_SEGMENTS.find((s) => s.id === segment)?.starterSlugs ?? []
    const resolved = slugs
      .map((slug) => ASSISTANT_STARTERS.find((s) => s.slug === slug))
      .filter((s): s is AssistantStarter => !!s)
    if (resolved.length >= 3) return resolved.slice(0, 3)
  }
  return pickStarters(ASSISTANT_STARTERS, 3)
}

// ─── Showcase scripts ─────────────────────────────────────────────────────────

export interface ShowcaseNodeSpec {
  id: string
  title: string
  subtitle: string
  /** 'start' | 'end' get the pill rendering; anything else is a node card. */
  category: NodeCategory | 'start' | 'end'
  /** Top-left anchor as a percentage of the stage. */
  x: number
  y: number
}

export interface ShowcaseScript {
  prompt: string
  /** Assembly order. */
  nodes: ShowcaseNodeSpec[]
  /** [fromId, toId] — draw order. */
  edges: [string, string][]
  result: string
}

/**
 * Every script lays out on one of two collision-proof grids for the stage's
 * 16:9 box and the 116×42 card size (see nodeDims in workflow-showcase):
 *
 * - Diamond: start(1,44) → source(12,40) → top(36,12) + bottom(36,64) →
 *   sink(63,38) → end(90,44). Source fans out, both branches converge — all
 *   edges point forward and no two cards share both an x- and y-band.
 * - Zigzag (5-node default): start(1,44) → (12,40) → (38,12) → (64,46) →
 *   end(90,44).
 */
export const SHOWCASE_SCRIPTS: Record<SegmentId | 'default', ShowcaseScript> = {
  research: {
    prompt: 'Every Monday, report last week’s traffic trends to Notion',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'ga', title: 'Analytics', subtitle: 'GA4 weekly pull', category: 'tool', x: 12, y: 40 },
      { id: 'llm', title: 'Analyze', subtitle: 'Find the trends', category: 'llm', x: 36, y: 12 },
      { id: 'agent', title: 'Report writer', subtitle: 'Draft summary', category: 'agent', x: 36, y: 64 },
      { id: 'notion', title: 'Notion', subtitle: 'Save to Reports', category: 'tool', x: 63, y: 38 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'ga'],
      ['ga', 'llm'],
      ['ga', 'agent'],
      ['llm', 'notion'],
      ['agent', 'notion'],
      ['notion', 'end'],
    ],
    result: 'Weekly traffic report saved to Notion',
  },
  content: {
    prompt: 'Draft replies to unanswered emails and post the launch note',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'gmail', title: 'Gmail', subtitle: 'Open threads', category: 'tool', x: 12, y: 40 },
      { id: 'llm', title: 'Draft replies', subtitle: 'Match the tone', category: 'llm', x: 36, y: 12 },
      { id: 'docs', title: 'Google Docs', subtitle: 'Launch note', category: 'tool', x: 36, y: 64 },
      { id: 'li', title: 'LinkedIn', subtitle: 'Publish post', category: 'tool', x: 63, y: 38 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'gmail'],
      ['start', 'docs'],
      ['gmail', 'llm'],
      ['llm', 'li'],
      ['docs', 'li'],
      ['li', 'end'],
    ],
    result: 'Drafts ready · launch post published',
  },
  data_ops: {
    prompt: 'Track unfulfilled orders and sync them into Airtable',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'shop', title: 'Shopify', subtitle: 'New orders', category: 'tool', x: 12, y: 40 },
      { id: 'tf', title: 'Normalize', subtitle: 'Clean the rows', category: 'transformer', x: 36, y: 12 },
      { id: 'cond', title: 'Priority?', subtitle: 'Rush first', category: 'conditional', x: 36, y: 64 },
      { id: 'air', title: 'Airtable', subtitle: 'Append rows', category: 'tool', x: 63, y: 38 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'shop'],
      ['shop', 'tf'],
      ['shop', 'cond'],
      ['tf', 'air'],
      ['cond', 'air'],
      ['air', 'end'],
    ],
    result: '12 orders synced · 2 flagged rush',
  },
  dev: {
    prompt: 'Watch new pull requests, triage them, and alert the team',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'gh', title: 'GitHub', subtitle: 'New PRs', category: 'tool', x: 12, y: 40 },
      { id: 'llm', title: 'Triage', subtitle: 'Risk & size', category: 'llm', x: 36, y: 12 },
      { id: 'cond', title: 'Critical?', subtitle: 'Route severity', category: 'conditional', x: 36, y: 64 },
      { id: 'slack', title: 'Slack', subtitle: 'Alert #eng', category: 'tool', x: 63, y: 38 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'gh'],
      ['gh', 'llm'],
      ['gh', 'cond'],
      ['llm', 'slack'],
      ['cond', 'slack'],
      ['slack', 'end'],
    ],
    result: '3 PRs triaged · 1 critical alert sent',
  },
  personal: {
    prompt: 'Plan my day from my calendar and chase the follow-ups',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'cal', title: 'Calendar', subtitle: 'Today’s events', category: 'tool', x: 12, y: 40 },
      { id: 'llm', title: 'Plan the day', subtitle: 'Timebox it', category: 'llm', x: 36, y: 12 },
      { id: 'tasks', title: 'Google Tasks', subtitle: 'Follow-ups', category: 'tool', x: 36, y: 64 },
      { id: 'cly', title: 'Calendly', subtitle: 'Book slots', category: 'tool', x: 63, y: 38 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'cal'],
      ['cal', 'llm'],
      ['cal', 'tasks'],
      ['llm', 'cly'],
      ['tasks', 'cly'],
      ['cly', 'end'],
    ],
    result: 'Day planned · 4 follow-ups scheduled',
  },
  default: {
    prompt: 'Watch for new requests, decide what matters, and act on them',
    nodes: [
      { id: 'start', title: 'Start', subtitle: '', category: 'start', x: 1, y: 44 },
      { id: 'fetch', title: 'Fetch', subtitle: 'Pull new items', category: 'tool', x: 12, y: 40 },
      { id: 'llm', title: 'Reason', subtitle: 'What matters?', category: 'llm', x: 38, y: 12 },
      { id: 'act', title: 'Act', subtitle: 'Take next step', category: 'tool', x: 64, y: 46 },
      { id: 'end', title: 'End', subtitle: '', category: 'end', x: 90, y: 44 },
    ],
    edges: [
      ['start', 'fetch'],
      ['fetch', 'llm'],
      ['llm', 'act'],
      ['act', 'end'],
    ],
    result: 'Done — ran end to end',
  },
}
