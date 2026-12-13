import Link from 'next/link'

const sections = [
  {
    id: 'start',
    title: 'Build your first workflow',
    paragraphs: [
      'Open Canvas and choose a workflow. Connect Start to a Response node, set a response body and run the workflow. Open the run history to check the final output. Deploy a version when you want other clients to run that snapshot.',
      'Use Files to store workspace documents. To search text by meaning, create a knowledge base in KB, keep the local embedding model selected and add a document. Wait for processing to finish before searching.',
    ],
  },
  {
    id: 'credentials',
    title: 'Connect a model or tool',
    paragraphs: [
      'Open Tools, choose an integration and add a credential. Use a dedicated key with the fewest permissions needed. Your provider may charge for tests or requests. Select the connected model in Chat or Composer before sending a message.',
      'For a local chat server, ask the installation owner to configure the Local model integration. Enter the token for that server only. If you run Ollama without authentication, enter ollama. Agent workflows require a model with tool support.',
      'For OAuth, create your own provider application and register the callback URL shown in the credential dialog. You can also use an app configured by the installation owner.',
    ],
  },
  {
    id: 'privacy',
    title: 'Data, privacy and support',
    paragraphs: [
      'This workspace runs on infrastructure chosen by its owner. The installation stores chats, uploads, audit events and workflow history. Workspace members can access shared data. Connected models and tools receive the inputs you send to them.',
      'Keep keys in Credentials. Avoid pasting secrets into chats, nodes, URLs or files. Treat exported workflows, backups and invitation links as private.',
      'For access or recovery, contact the installation owner. For support, share the version and the steps to reproduce the issue with sample data. Remove keys, private text, screenshots and hostnames before sharing. No report is sent automatically.',
    ],
  },
]

export default function Guide() {
  return (
    <main className="h-full w-full overflow-y-auto bg-background text-foreground">
      <article className="mx-auto flex max-w-2xl flex-col gap-8 px-6 py-12">
        <header className="space-y-2">
          <Link href="/" className="text-xs font-medium text-muted-foreground hover:underline">
            ModuleX Community
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight">Workspace guide</h1>
        </header>
        {sections.map(section => (
          <section key={section.id} id={section.id} className="scroll-mt-8 space-y-3 border-t pt-6">
            <h2 className="text-lg font-medium">{section.title}</h2>
            {section.paragraphs.map(text => (
              <p key={text} className="text-sm leading-6 text-muted-foreground">{text}</p>
            ))}
          </section>
        ))}
      </article>
    </main>
  )
}
