import Editor, { loader } from '@monaco-editor/react'

// Register the local loader before mounting either editor.
loader.config({ paths: { vs: '/vendor/monaco/vs' } })
export default Editor
