// Modified for the self-hosted version of ModuleX.
/** Load the PDF reader only when needed and extract text in the browser. */
export async function extractPdfText(file: File): Promise<string> {
  const pdfjs = await import('pdfjs-dist')
  pdfjs.GlobalWorkerOptions.workerSrc = new URL(
    'pdfjs-dist/build/pdf.worker.min.mjs',
    import.meta.url
  ).toString()

  const data = await file.arrayBuffer()
  const loadingTask = pdfjs.getDocument({ data })
  try {
    const doc = await loadingTask.promise
    const pages: string[] = []
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i)
      const textContent = await page.getTextContent()
      pages.push(
        textContent.items
          .map(item => ('str' in item ? item.str : ''))
          .join(' ')
          .trim()
      )
    }
    return pages.filter(Boolean).join('\n\n')
  } finally {
    void loadingTask.destroy()
  }
}
