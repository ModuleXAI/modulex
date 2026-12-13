import { AnalyticsTabs } from '@/components/analytics/analytics-tabs'
import { HeadBar } from '@/components/shell/head-bar'
import type { Metadata } from 'next'
import { Suspense } from 'react'

export const metadata: Metadata = { title: 'Stats' }

export default function Page() {
  // Suspense boundary required for AnalyticsTabs' useSearchParams (?tab=).
  return (
    <>
      <HeadBar label="Stats" />
      <Suspense>
        <AnalyticsTabs />
      </Suspense>
    </>
  )
}
