export type TelemetryPreferenceStorage = Pick<Storage, 'getItem' | 'setItem'>

const TELEMETRY_PREFERENCE_PREFIX = 'modulex:telemetry:v1:organization:'

export function telemetryPreferenceKey(organizationId: string): string {
  return `${TELEMETRY_PREFERENCE_PREFIX}${organizationId}`
}

export function readTelemetryPreference(
  storage: TelemetryPreferenceStorage,
  organizationId: string
): boolean {
  return storage.getItem(telemetryPreferenceKey(organizationId)) === '1'
}

export function writeTelemetryPreference(
  storage: TelemetryPreferenceStorage,
  organizationId: string,
  enabled: boolean
): void {
  storage.setItem(telemetryPreferenceKey(organizationId), enabled ? '1' : '0')
}
