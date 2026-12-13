'use client'

import { Part } from '@/components/artifact/artifact-context'
import { ReasoningContent } from './reasoning-content'
import { StreamFilesArtifactContent } from './stream-files-artifact-content'
import { ToolInvocationContent } from './tool-invocation-content'

export function ArtifactContent({ part }: { part: Part | null }) {
  if (!part) return null

  switch (part.type) {
    case 'tool-invocation':
      return <ToolInvocationContent toolInvocation={part.toolInvocation} />
    case 'reasoning':
      return <ReasoningContent reasoningText={part.reasoningText} />;
    case 'stream-files':
      return <StreamFilesArtifactContent files={part.files} initialSelectedFile={part.selectedFile} />
    default:
      return (
        <div className="p-4">Details for this part type are not available</div>
      )
  }
}
