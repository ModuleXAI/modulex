// Modified for the self-hosted version of ModuleX.
/**
 * Integration-themed conversation starters for the assistant's new-chat landing.
 *
 * Each starter is a real, runnable scenario phrased the way a user would ask the
 * assistant — paired with the owning integration's slug and the *verbatim*
 * Iconify `logo` string from that integration's `manifest.py` in
 * modulex-integrations. The namespace is intentionally mixed (`logos:` public
 * set vs in-house `modulex:` set); every name here was cross-checked against the
 * manifests and the locally bundled `lib/icons/modulex.json`, so all of them
 * resolve through `<ToolLogo>` without hitting the `lucide:blocks` placeholder.
 * Do NOT derive the logo from the slug — pass `logo` through unchanged.
 */
export interface AssistantStarter {
  /** The prompt shown on the chip AND pre-filled into the composer on click. */
  text: string
  /** Integration slug — stable identity + provider-family grouping. */
  slug: string
  /** Verbatim Iconify name from the integration manifest. */
  logo: string
}

export const ASSISTANT_STARTERS: AssistantStarter[] = [
  { text: 'Schedule a Google Meet for tomorrow at 3pm with the design team', slug: 'google_meet', logo: 'modulex:google_meet-themed' },
  { text: 'Create a calendar event for the Q3 kickoff next Monday morning', slug: 'google_calendar', logo: 'logos:google-calendar' },
  { text: 'Send an email to recipient@example.org with the project recap', slug: 'gmail', logo: 'logos:google-gmail' },
  { text: "Add a new row to my budget spreadsheet for this month's expenses", slug: 'google_sheets', logo: 'modulex:google_sheets' },
  { text: 'Draft a Google Doc for the launch announcement', slug: 'google_docs', logo: 'modulex:google_docs' },
  { text: 'Create a shared Drive folder for the new client and add an intake doc', slug: 'google_drive', logo: 'logos:google-drive' },
  { text: 'Add a task to follow up with the vendor by Friday', slug: 'google_tasks', logo: 'modulex:google_tasks' },
  { text: "Build a quick feedback form and pull this week's responses", slug: 'google_forms', logo: 'modulex:google_forms' },
  { text: "Run a GA4 report on last month's top traffic sources", slug: 'google_analytics', logo: 'logos:google-analytics' },
  { text: 'Post the release note to Slack #announcements', slug: 'slack', logo: 'logos:slack-icon' },
  { text: 'Create a Notion page for the sprint retro notes', slug: 'notion', logo: 'logos:notion-icon' },
  { text: 'Open a GitHub issue from this bug report', slug: 'github', logo: 'modulex:github-themed' },
  { text: 'Open a pull request from my feature branch into main', slug: 'github', logo: 'modulex:github-themed' },
  { text: 'Create a Linear issue for the login regression and assign it to me', slug: 'linear', logo: 'modulex:linear-themed' },
  { text: 'File a Jira ticket for the checkout crash and move it to In Progress', slug: 'jira', logo: 'logos:jira' },
  { text: 'Add a new HubSpot contact and create a deal for the trial signup', slug: 'hubspot', logo: 'modulex:hubspot' },
  { text: 'Create a Salesforce lead from this inbound inquiry', slug: 'salesforce', logo: 'modulex:salesforce' },
  { text: 'Find Shopify orders from this week that are still unfulfilled', slug: 'shopify', logo: 'logos:shopify' },
  { text: 'Send a Telegram message to the ops channel about the deploy', slug: 'telegram', logo: 'logos:telegram' },
  { text: 'Set up a Zoom meeting for the client demo and grab the recording link', slug: 'zoom', logo: 'logos:zoom-icon' },
  { text: 'Add a row to my Airtable leads table for the new signup', slug: 'airtable', logo: 'logos:airtable' },
  { text: 'Send an SMS reminder to the customer about their appointment', slug: 'twilio', logo: 'logos:twilio-icon' },
  { text: 'Post the standup summary to the Microsoft Teams engineering channel', slug: 'microsoft_teams', logo: 'logos:microsoft-teams' },
  { text: 'Draft an Outlook reply to the contract email and flag it for follow-up', slug: 'microsoft_outlook', logo: 'modulex:microsoft_outlook' },
  { text: 'Create a Monday.com item for the new onboarding request', slug: 'monday', logo: 'logos:monday-icon' },
  { text: 'Create a ClickUp task for the QA pass and tag it urgent', slug: 'clickup', logo: 'modulex:clickup' },
  { text: 'Generate a Calendly scheduling link for a 30-minute intro', slug: 'calendly', logo: 'modulex:calendly' },
  { text: 'Reply to the open Intercom conversation with the refund policy', slug: 'intercom', logo: 'modulex:intercom-themed' },
  { text: 'Send a DocuSign signature request for the NDA to the new hire', slug: 'docusign', logo: 'modulex:docusign' },
  { text: 'Trigger a PagerDuty incident for the API outage and page the on-call', slug: 'pagerduty', logo: 'logos:pagerduty-icon' },
  { text: 'Show me the unresolved Sentry issues for the web project', slug: 'sentry', logo: 'modulex:sentry-themed' },
  { text: 'Insert a new row into my Supabase users table', slug: 'supabase', logo: 'logos:supabase-icon' },
  { text: 'Create a Square invoice for the consulting hours and send it', slug: 'square', logo: 'logos:square' },
  { text: 'Add a deal to my Pipedrive pipeline for the enterprise trial', slug: 'pipedrive', logo: 'modulex:pipedrive-themed' },
  { text: 'Pull the latest responses from my Typeform survey', slug: 'typeform', logo: 'modulex:typeform-themed' },
  { text: 'Publish a LinkedIn post announcing our new release', slug: 'linkedin', logo: 'logos:linkedin-icon' },
  { text: 'Convert this script to speech with ElevenLabs', slug: 'elevenlabs', logo: 'modulex:elevenlabs-themed' },
]

/**
 * Groups starters that share a vendor so a single shown set never reads as
 * "three Google tools". All `google_*` (plus Gmail) collapse to one family;
 * `microsoft_*` to another; everything else is its own family.
 */
function starterFamily(slug: string): string {
  if (slug === 'gmail' || slug.startsWith('google_')) return 'google'
  if (slug.startsWith('microsoft_')) return 'microsoft'
  return slug
}

/**
 * Picks `count` starters at random, preferring provider diversity (at most one
 * per family) and falling back to fill if diversity can't reach `count`.
 *
 * MUST be called client-side, after mount (e.g. in an effect) — never during
 * render or SSR — because the `Math.random()` shuffle would otherwise desync
 * React hydration. This is the tunable selection seam: change `count`, the
 * diversity rule, or the shuffle here without touching the UI.
 */
export function pickStarters(
  pool: AssistantStarter[],
  count: number
): AssistantStarter[] {
  const shuffled = [...pool]
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]]
  }

  const picked: AssistantStarter[] = []
  const usedFamilies = new Set<string>()
  for (const starter of shuffled) {
    if (picked.length >= count) break
    const family = starterFamily(starter.slug)
    if (usedFamilies.has(family)) continue
    usedFamilies.add(family)
    picked.push(starter)
  }
  if (picked.length < count) {
    for (const starter of shuffled) {
      if (picked.length >= count) break
      if (!picked.includes(starter)) picked.push(starter)
    }
  }
  return picked
}
