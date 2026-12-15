import { expect, test } from 'bun:test'
import { renderToStaticMarkup } from 'react-dom/server'
import { LocalSignIn } from './local-sign-in'

for (const mode of ['login', 'register'] as const) {
  test(`${mode} cannot submit account data in a URL before hydration`, () => {
    const html = renderToStaticMarkup(<LocalSignIn mode={mode} returnTo="/" />)
    const form = html.match(/<form\b[^>]*>/)?.[0]
    expect(form).toContain('method="post"')
    expect(form).toContain(`action="/backend/local/${mode === 'login' ? 'login' : 'register'}"`)
    const controls = html.match(/<(?:input|button)\b[^>]*>/g) ?? []
    expect(controls.length).toBe(3)
    expect(html).not.toMatch(/Create account|Setup code|sign-up|Invitation code/i)
    for (const control of controls) expect(control).toMatch(/\bdisabled\b/)
  })
}
