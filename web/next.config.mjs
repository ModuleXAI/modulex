// Modified for the self-hosted version of ModuleX.
import { cpSync } from 'node:fs'

// Match the editor worker files to the locked package, including on native builds.
cpSync(new URL('./node_modules/monaco-editor/min/vs', import.meta.url),
  new URL('./public/vendor/monaco/vs', import.meta.url), { recursive: true })

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
  poweredByHeader: false,
  // 2026-07 URL flatten: /workflow-builder → /canvas, /settings/{knowledge,
  // files,browse,analytics,logs} → top-level segments, and the legacy
  // /organizations/[slug]/settings tree retired. Permanent (308) so old
  // bookmarks, emails, and backend-emitted links keep working; query strings
  // pass through automatically on the plain rules.
  async redirects() {
    return [
      { source: '/workflow-builder/:path*', destination: '/canvas/:path*', permanent: true },
      { source: '/settings/knowledge/:path*', destination: '/knowledge/:path*', permanent: true },
      { source: '/settings/files/:path*', destination: '/files/:path*', permanent: true },
      { source: '/settings/browse/:path*', destination: '/integrations/:path*', permanent: true },
      { source: '/settings/analytics/:path*', destination: '/analytics/:path*', permanent: true },
      { source: '/settings/logs/:path*', destination: '/logs/:path*', permanent: true },
      { source: '/settings/credentials', destination: '/integrations?view=credentials', permanent: true },
      { source: '/organizations/:slug/settings/knowledge/:path*', destination: '/knowledge/:path*', permanent: true },
      { source: '/organizations/:slug/settings/files/:path*', destination: '/files/:path*', permanent: true },
      { source: '/organizations/:slug/settings/browse/:tool', destination: '/integrations?tool=:tool', permanent: true },
      { source: '/organizations/:slug/settings/browse', destination: '/integrations', permanent: true },
      { source: '/organizations/:slug/settings/analytics', destination: '/analytics', permanent: true },
      { source: '/organizations/:slug/settings/logs', destination: '/logs', permanent: true },
      { source: '/organizations/:slug/settings/credentials', destination: '/integrations?view=credentials', permanent: true },
      { source: '/organizations/:slug/settings/users', destination: '/settings/users', permanent: true },
      { source: '/organizations/:slug/settings', destination: '/settings', permanent: true },
    ]
  },
  compiler: {
    // Responses and exception objects can carry user content even in local development.
    removeConsole: true
  },
  transpilePackages: ['react-markdown'],
  experimental: {
    cpus: 2,
    optimizePackageImports: [
      'lucide-react',
      'sonner',
      '@tanstack/react-table',
      'date-fns',
      '@iconify/react'
    ]
  },
  turbopack: {
    root: process.cwd()
  },
  outputFileTracingRoot: process.cwd(),
  images: {
    remotePatterns: []
  }
}

export default nextConfig
