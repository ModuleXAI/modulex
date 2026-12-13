export function setCookie(name: string, value: string, days = 30) {
  const date = new Date()
  date.setTime(date.getTime() + days * 24 * 60 * 60 * 1000)
  const expires = `expires=${date.toUTCString()}`
  // Encode value to handle special characters (quotes, commas, etc.)
  const encodedValue = encodeURIComponent(value)

  // Warn if cookie is too large (browsers typically limit to 4KB per cookie)
  const cookieString = `${name}=${encodedValue};${expires};path=/`
  if (cookieString.length > 4096) {
    console.warn(`[setCookie] Cookie '${name}' is ${cookieString.length} bytes, which may exceed browser limits (4KB). Consider using localStorage instead.`)
  }

  document.cookie = cookieString
}

export function getCookie(name: string): string | null {
  const cookies = document.cookie.split(';')
  for (const cookie of cookies) {
    const trimmedCookie = cookie.trim()
    // Find first = to separate name from value
    // This handles cases where value contains = characters
    const firstEqualIndex = trimmedCookie.indexOf('=')
    if (firstEqualIndex === -1) continue

    const cookieName = trimmedCookie.slice(0, firstEqualIndex)
    const cookieValue = trimmedCookie.slice(firstEqualIndex + 1)

    if (cookieName === name) {
      // Decode value to restore original string
      if (!cookieValue) return null
      try {
        const decodedValue = decodeURIComponent(cookieValue)

        // Extra validation: if it looks like JSON, check if it's properly terminated
        if (decodedValue.startsWith('{') || decodedValue.startsWith('[')) {
          // Count opening and closing braces/brackets as a basic validation
          const openBraces = (decodedValue.match(/\{/g) || []).length
          const closeBraces = (decodedValue.match(/\}/g) || []).length
          const openBrackets = (decodedValue.match(/\[/g) || []).length
          const closeBrackets = (decodedValue.match(/\]/g) || []).length

          if (openBraces !== closeBraces || openBrackets !== closeBrackets) {
            console.warn(`[getCookie] Cookie '${name}' appears to be truncated JSON (mismatched braces/brackets)`)
            return null
          }
        }

        return decodedValue
      } catch (e) {
        console.error('[getCookie] Failed to decode cookie value:', e)
        return null
      }
    }
  }
  return null
}

export function deleteCookie(name: string) {
  document.cookie = `${name}=;expires=Thu, 01 Jan 1970 00:00:00 GMT;path=/`
}
