// Modified for the self-hosted version of ModuleX.
// Flat config (ESLint 9/10 + eslint-config-next 16). Replaces .eslintrc.json
// ("extends": "next/core-web-vitals"), which `next lint` consumed before Next 16
// removed that command.
import nextCoreWebVitals from 'eslint-config-next/core-web-vitals'

const eslintConfig = [
  ...nextCoreWebVitals,
  {
    ignores: [
      '.next/**',
      'out/**',
      'build/**',
      'node_modules/**',
      'public/vendor/monaco/**', // Copied verbatim from the locked editor package.
      'next-env.d.ts',
      '**/*.test.ts',
      '**/*.test.tsx',
    ],
  },
  {
    // eslint-config-next 16 enables the aggressive react-hooks v6 (React
    // Compiler-era) rules as errors. They flag many existing, legitimate
    // patterns and are forward-looking, not bugs — keep them visible as
    // warnings during migration (none are deploy-gating; the build doesn't
    // lint). exhaustive-deps was already a warning pre-migration; preserve that.
    rules: {
      'react-hooks/exhaustive-deps': 'warn',
      'react-hooks/set-state-in-effect': 'warn',
      'react-hooks/refs': 'warn',
      'react-hooks/immutability': 'warn',
      'react-hooks/static-components': 'warn',
      'react-hooks/incompatible-library': 'warn',
      'react-hooks/error-boundaries': 'warn',
      'react-hooks/preserve-manual-memoization': 'warn',
      'react-hooks/purity': 'warn',
      'react-hooks/use-memo': 'warn',
    },
  },
]

export default eslintConfig
