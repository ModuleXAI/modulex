import type { ReactNode } from 'react'
import { AuthBrandPanel } from '@/components/auth/auth-brand-panel'
import './auth-screen.css'

interface AuthScreenProps {
  children: ReactNode
}

export function AuthScreen({ children }: AuthScreenProps) {
  return (
    <div className="dark auth-screen">
      <AuthBrandPanel />
      <section className="auth-form-panel">
        <div className="auth-form-panel__inner">{children}</div>
      </section>
    </div>
  )
}
