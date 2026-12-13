'use client'

import { OrganizationGuard } from '@/components/organization-guard'
import { VisulexProvider } from '@/components/visulex/visulex-context'
import { ReactNode } from 'react'
import { ArtifactProvider } from './artifact-context'
import { ChatArtifactContainer } from './chat-artifact-container'

export default function ArtifactRoot({ children }: { children: ReactNode }) {
  return (
    <ArtifactProvider>
      <VisulexProvider>
        <OrganizationGuard>
          <ChatArtifactContainer>{children}</ChatArtifactContainer>
        </OrganizationGuard>
      </VisulexProvider>
    </ArtifactProvider>
  )
}
