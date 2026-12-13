'use client'

export function AuthBrandPanel() {
  return (
    <aside className="auth-brand-panel">
      <div className="auth-brand-panel__grid-bg" aria-hidden />
      <div className="auth-brand-panel__glow-outer" aria-hidden />
      <div className="auth-brand-panel__glow-inner" aria-hidden />

      <div className="auth-brand-panel__brand">
        <img src="/modulex-text-logo.svg" alt="" />
      </div>

      <div className="auth-brand-panel__content">
        <span className="auth-brand-panel__eyebrow">
          <span className="auth-brand-panel__eyebrow-dot" aria-hidden />
          Modulex
          <span className="auth-brand-panel__eyebrow-version">v0.1</span>
        </span>

        <h1 className="auth-brand-panel__tagline">
          Every workflow.
          <br />
          <span className="auth-brand-panel__tagline-accent">One workspace.</span>
        </h1>

        <p className="auth-brand-panel__lede">
          AI-native workflow automation — chat-first composition, a visual node
          builder, and agents coordinated on one shared canvas.
        </p>
      </div>

      <ul className="auth-brand-panel__pills">
        <li className="auth-brand-panel__pill">
          <span className="auth-brand-panel__pill-dot" aria-hidden />Workflows
        </li>
        <li className="auth-brand-panel__pill">
          <span className="auth-brand-panel__pill-dot" aria-hidden />Agents
        </li>
        <li className="auth-brand-panel__pill">
          <span className="auth-brand-panel__pill-dot" aria-hidden />Composer
        </li>
        <li className="auth-brand-panel__pill">
          <span className="auth-brand-panel__pill-dot" aria-hidden />Audit
        </li>
      </ul>
    </aside>
  )
}
