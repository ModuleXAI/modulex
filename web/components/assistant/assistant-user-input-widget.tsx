'use client'

import { memo } from 'react'
import type { UserInputRequestContentBlock } from '@/lib/types/assistant'
import {
  FreeTextWidget,
  MultiChoiceWidget,
  SingleChoiceWidget,
  UnsupportedKindWidget,
  YesNoWidget,
} from '@/components/composer/composer-user-input-widget'
import { CredentialPopup } from '@/components/composer/credential-popup'
import { AssistantActionApproval } from './assistant-action-approval'

/**
 * Assistant HITL dispatcher.
 *
 * Same kinds as composer (single/multi/yes_no/free_text/credential_request) —
 * the choice widgets and credential popup are reused verbatim — but a `yes_no`
 * question whose `context.action === 'execute_integration_tool'` is rendered as
 * the distinct Run/Cancel action-approval card (brief §5.2) instead of a plain
 * yes/no.
 */
interface Props {
  block: UserInputRequestContentBlock
}

export const AssistantUserInputWidget = memo(function AssistantUserInputWidget({
  block,
}: Props) {
  const req = block.request

  if (req.kind === 'yes_no') {
    const ctx = req.context as Record<string, unknown> | null | undefined
    if (ctx?.action === 'execute_integration_tool') {
      return <AssistantActionApproval request={req} answered={block.answered} />
    }
    return <YesNoWidget request={req} answered={block.answered} />
  }
  if (req.kind === 'single_choice') {
    return <SingleChoiceWidget request={req} answered={block.answered} />
  }
  if (req.kind === 'free_text') {
    return <FreeTextWidget request={req} answered={block.answered} />
  }
  if (req.kind === 'multi_choice') {
    return <MultiChoiceWidget request={req} answered={block.answered} />
  }
  if (req.kind === 'credential_request') {
    return <CredentialPopup request={req} answered={block.answered} />
  }

  const unknown = req as unknown as { kind: string; message: string }
  return <UnsupportedKindWidget kind={unknown.kind} message={unknown.message} />
})

export default AssistantUserInputWidget
