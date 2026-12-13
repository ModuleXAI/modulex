import {
  File,
  FileCode,
  FileJson,
  FileSpreadsheet,
  FileText,
  Globe,
  Presentation,
  type LucideIcon,
} from 'lucide-react'

const FILE_TYPE_ICONS: Record<string, LucideIcon> = {
  pdf: FileText,
  doc: FileText,
  docx: FileText,
  txt: FileText,
  md: FileCode,
  html: Globe,
  json: FileJson,
  csv: FileSpreadsheet,
  xlsx: FileSpreadsheet,
  pptx: Presentation,
}

export function fileTypeIcon(fileType: string): LucideIcon {
  return FILE_TYPE_ICONS[fileType.toLowerCase()] ?? File
}

export { formatFileSize, formatRelativeTime } from '@/lib/format'
