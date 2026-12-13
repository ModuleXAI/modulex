'use client'

import * as React from 'react'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

export const CSV_RENDER_ROW_CAP = 500

/**
 * Minimal RFC 4180-style parse: quoted fields, "" escapes, embedded
 * delimiters/newlines inside quotes. Good for display; deliberately not a
 * full dialect engine — gnarly quoting beyond this renders as-is rather than
 * being guessed at. Stops after `maxRows` so huge files stay cheap.
 */
function parseDelimited(text: string, delimiter: string, maxRows: number): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let inQuotes = false

  const pushField = () => {
    row.push(field)
    field = ''
  }
  const pushRow = () => {
    pushField()
    rows.push(row)
    row = []
  }

  for (let i = 0; i < text.length && rows.length < maxRows; i++) {
    const char = text[i]
    if (inQuotes) {
      if (char === '"') {
        if (text[i + 1] === '"') {
          field += '"'
          i++
        } else {
          inQuotes = false
        }
      } else {
        field += char
      }
    } else if (char === '"' && field === '') {
      inQuotes = true
    } else if (char === delimiter) {
      pushField()
    } else if (char === '\n') {
      pushRow()
    } else if (char !== '\r') {
      field += char
    }
  }
  if ((field !== '' || row.length > 0) && rows.length < maxRows) pushRow()
  return rows
}

interface CsvTableProps {
  text: string
  delimiter?: string
}

/** Read-only tabular render of CSV/TSV text: first row = header, capped rows. */
export function CsvTable({ text, delimiter = ',' }: CsvTableProps) {
  const rows = React.useMemo(
    () => parseDelimited(text, delimiter, CSV_RENDER_ROW_CAP + 1),
    [text, delimiter]
  )

  if (rows.length === 0) {
    return <p className="p-4 text-sm text-muted-foreground">Empty file</p>
  }

  const [header, ...body] = rows
  const capped = rows.length > CSV_RENDER_ROW_CAP

  return (
    <div className="h-full overflow-auto">
      <Table>
        <TableHeader>
          <TableRow>
            {header.map((cell, i) => (
              <TableHead key={i} className="whitespace-nowrap font-mono text-xs">
                {cell}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {body.map((cells, rowIndex) => (
            <TableRow key={rowIndex}>
              {cells.map((cell, cellIndex) => (
                <TableCell key={cellIndex} className="whitespace-nowrap font-mono text-xs">
                  {cell}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {capped && (
        <p className="p-3 text-xs text-muted-foreground">
          Showing the first {CSV_RENDER_ROW_CAP} rows
        </p>
      )}
    </div>
  )
}
