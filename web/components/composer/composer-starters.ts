export interface ComposerStarter {
  slug: string
  integration: string
  logo: string
  label: string
  prompt: string
  usesFiles: boolean
}

export const COMPOSER_STARTERS = [
  {
    slug: 'slack',
    integration: 'Slack',
    logo: 'logos:slack-icon',
    label: 'Keep a decision log',
    prompt:
      'Review messages posted in a selected Slack channel each afternoon. Identify confirmed decisions, action items, owners, and deadlines. Create a dated Markdown decision log in ModuleX Files when one does not exist, otherwise append only the new entries. Preserve links to the source messages and avoid recording the same decision twice.',
    usesFiles: true,
  },
  {
    slug: 'gmail',
    integration: 'Gmail',
    logo: 'logos:google-gmail',
    label: 'Build an inbox briefing',
    prompt:
      'Every weekday morning, review unread Gmail threads from the last 24 hours. Classify them by urgency, identify messages that need a reply, and summarize the recommended next action. Write the result to a dated Markdown briefing in ModuleX Files, grouped into urgent, follow-up, and informational sections with links back to each thread.',
    usesFiles: true,
  },
  {
    slug: 'github',
    integration: 'GitHub',
    logo: 'modulex:github-themed',
    label: 'Maintain a bug triage report',
    prompt:
      'When a new GitHub issue is opened with a bug label, analyze its severity, affected area, reproduction quality, and similarity to recent issues. Append a concise triage entry to the bug report in ModuleX Files, including the issue link and recommended owner. Do not append an entry when the issue is clearly a duplicate already present in the report.',
    usesFiles: true,
  },
  {
    slug: 'linear',
    integration: 'Linear',
    logo: 'modulex:linear-themed',
    label: 'Plan work from customer notes',
    prompt:
      'Read the latest customer-feedback Markdown file from ModuleX Files, group repeated requests by product area, and identify the requests with the clearest user impact. Create one Linear issue for each accepted theme with a concise problem statement, supporting evidence, and acceptance criteria. Append the created issue links to the source file so the feedback has a durable audit trail.',
    usesFiles: true,
  },
  {
    slug: 'google_calendar',
    integration: 'Google Calendar',
    logo: 'logos:google-calendar',
    label: 'Prepare meetings from context',
    prompt:
      'Thirty minutes before a customer meeting in Google Calendar, read the matching account brief from ModuleX Files. Create a focused agenda containing open decisions, unresolved risks, and questions for the attendees, then write a dated preparation note back to Files. If no matching brief is available, produce a short fallback agenda from the calendar description instead of failing.',
    usesFiles: true,
  },
  {
    slug: 'hubspot',
    integration: 'HubSpot',
    logo: 'modulex:hubspot',
    label: 'Archive a pipeline snapshot',
    prompt:
      'Every Friday afternoon, review HubSpot deals that changed stage during the week. Highlight stalled opportunities, unexpected value changes, missing next steps, and deals likely to close soon. Write a dated pipeline snapshot to ModuleX Files with totals by stage and a prioritized risk section, while excluding closed-lost deals from earlier reporting periods.',
    usesFiles: true,
  },
  {
    slug: 'sentry',
    integration: 'Sentry',
    logo: 'modulex:sentry-themed',
    label: 'Keep incident notes current',
    prompt:
      'When Sentry reports a new critical production issue, read the relevant runbook from ModuleX Files and summarize the error, affected release, frequency, and likely customer impact. Append a timestamped incident entry with the recommended first response to the incident log in Files. Group repeated events under the existing incident instead of creating duplicate entries.',
    usesFiles: true,
  },
  {
    slug: 'shopify',
    integration: 'Shopify',
    logo: 'logos:shopify',
    label: 'Catch risky orders',
    prompt:
      'Every two hours, find paid Shopify orders above the configured value threshold that remain unfulfilled longer than expected. Rank them by customer impact, explain why each order needs attention, and post a compact alert to the operations Slack channel. Send only newly risky orders and include direct order links for follow-up.',
    usesFiles: false,
  },
  {
    slug: 'google_sheets',
    integration: 'Google Sheets',
    logo: 'modulex:google_sheets',
    label: 'Flag operational anomalies',
    prompt:
      'When a new row is added to the operations spreadsheet, validate required fields and compare numeric values with the recent range for that category. Explain likely anomalies in plain language, assign a severity, and notify the appropriate Slack channel only when review is needed. Include the row reference and avoid alerting on incomplete drafts.',
    usesFiles: false,
  },
  {
    slug: 'typeform',
    integration: 'Typeform',
    logo: 'modulex:typeform-themed',
    label: 'Qualify onboarding requests',
    prompt:
      'For each new Typeform onboarding submission, check that contact and company details are complete, summarize the requested outcome, and score the request using fit, urgency, and implementation complexity. Create or update the matching HubSpot contact for qualified submissions and route incomplete responses to a manual-review Slack channel.',
    usesFiles: false,
  },
  {
    slug: 'supabase',
    integration: 'Supabase',
    logo: 'logos:supabase-icon',
    label: 'Watch critical data changes',
    prompt:
      'Monitor inserts and updates to a selected Supabase table containing business-critical records. Detect unexpected state transitions, missing relationships, and unusually large value changes, then generate a concise explanation and notify Slack with the record identifier. Ignore routine updates and redact sensitive field values from the alert.',
    usesFiles: false,
  },
  {
    slug: 'intercom',
    integration: 'Intercom',
    logo: 'modulex:intercom-themed',
    label: 'Surface churn-risk conversations',
    prompt:
      'Review newly updated Intercom conversations for negative sentiment, repeated unresolved problems, cancellation intent, or unusually long response times. For high-risk conversations, create a Linear follow-up with the customer context, a concise issue summary, and the recommended owner. Do not create another issue when an open follow-up already exists.',
    usesFiles: false,
  },
  {
    slug: 'microsoft_teams',
    integration: 'Microsoft Teams',
    logo: 'logos:microsoft-teams',
    label: 'Share a delivery briefing',
    prompt:
      'At the end of each workday, gather completed, delayed, and blocked delivery items from the current workflow context. Turn them into a concise leadership briefing organized by outcome, risk, and next action, then post it to a selected Microsoft Teams channel. Omit empty sections and mention owners only for items that need intervention.',
    usesFiles: false,
  },
  {
    slug: 'airtable',
    integration: 'Airtable',
    logo: 'logos:airtable',
    label: 'Review content requests',
    prompt:
      'When a new content request appears in Airtable, classify its topic, target channel, audience, urgency, and completeness. If the brief is actionable, create a structured Linear issue with acceptance criteria and the requested deadline; otherwise update the Airtable record with the exact information still needed and leave it in review.',
    usesFiles: false,
  },
  {
    slug: 'twilio',
    integration: 'Twilio',
    logo: 'logos:twilio-icon',
    label: 'Prevent missed appointments',
    prompt:
      'Check tomorrow’s appointments each evening and identify customers who have not confirmed. Send a personalized Twilio SMS containing the appointment time and a simple confirmation request, then notify the scheduling team about unanswered reminders the next morning. Respect the customer timezone and never send outside the configured contact window.',
    usesFiles: false,
  },
] as const satisfies readonly ComposerStarter[]

export function pickComposerStarters(
  pool: readonly ComposerStarter[],
  count: number,
  random: () => number = Math.random
): ComposerStarter[] {
  if (count <= 0 || pool.length === 0) return []

  const shuffled = [...pool]
  for (let index = shuffled.length - 1; index > 0; index -= 1) {
    const sample = Math.max(0, Math.min(1 - Number.EPSILON, random()))
    const swapIndex = Math.floor(sample * (index + 1))
    ;[shuffled[index], shuffled[swapIndex]] = [
      shuffled[swapIndex],
      shuffled[index],
    ]
  }

  const selected: ComposerStarter[] = []
  const seenSlugs = new Set<string>()

  for (const starter of shuffled) {
    if (seenSlugs.has(starter.slug)) continue
    selected.push(starter)
    seenSlugs.add(starter.slug)
    if (selected.length === count) break
  }

  return selected
}
