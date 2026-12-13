export interface BaseNotification {
  id: string
  notification_type: string
  notification_topic?: string
  message: string
  notification_url?: string | null
  notified_at: string
  created_at: string
  expires_at: string | null
  read_at?: string | null
}

export interface InvitationNotification extends BaseNotification {
  notification_type: 'invitation'
  organization_id: string
  organization_name: string
  role: string
  invited_by_email: string
  invitation_message?: string
}

export type Notification = InvitationNotification | BaseNotification

export interface NotificationResponse {
  notifications: Notification[]
  total_count: number
  unread_count: number
}

export interface AcceptInvitationResponse {
  success: boolean
  // Complete sentence, e.g. "Successfully joined organization '<Org>' as <role>".
  message: string
  // The backend nests the joined org here (not flat organization_* fields).
  organization?: {
    id: string
    name: string
    slug: string
  }
  role?: string
}

export interface RejectInvitationResponse {
  success: boolean
  message: string
  organization_name: string
}

export interface NotificationErrorResponse {
  detail: string | {
    message: string
    code: string
  }
}
