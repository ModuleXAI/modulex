import { db } from '../lib/database.js';

interface Membership {
  userId: string;
  email: string;
  username: string;
  role: 'owner' | 'admin' | 'member';
}

/** A cached membership must never extend the lifetime of a revoked session. */
export async function checkOrgMembership(
  digest: string, organizationId: string,
): Promise<Membership | null> {
  const rows = await db.query<Membership>(`
    SELECT u.id AS "userId", u.email, u.username, om.role
      FROM local_sessions s
      JOIN users u ON u.id = s.user_id AND u.is_active
      JOIN organization_members om ON om.user_id = u.id AND om.is_active
      JOIN organizations o ON o.id = om.organization_id AND o.is_active
     WHERE s.digest = $1 AND s.expires_at > NOW() AND o.id = $2
       AND EXISTS (SELECT 1 FROM users WHERE role = 'INSTANCE_ADMIN' AND is_active)
  `, [digest, organizationId]);
  return rows[0] ?? null;
}
