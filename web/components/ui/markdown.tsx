import { FC, memo } from 'react'
import Markdown from 'react-markdown'
import type { Options } from 'react-markdown'

interface MarkdownProps extends Options {
  className?: string
}

function MarkdownBlock({ className, ...props }: MarkdownProps) {
  return (
    <div className={className}>
      <Markdown {...props} />
    </div>
  )
}

export const MemoizedReactMarkdown: FC<MarkdownProps> = memo(
  MarkdownBlock,
  (prevProps, nextProps) =>
    prevProps.children === nextProps.children &&
    prevProps.className === nextProps.className
)
