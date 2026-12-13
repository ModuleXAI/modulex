/**
 * Lightweight in-memory stats tracker
 * Updated in real-time via events - NO expensive fetchSockets() calls
 *
 * Performance: O(1) for all operations
 * Memory: ~100 bytes per organization
 */

interface OrgStats {
  total: number;
  active: number;
  idle: number;
}

class StatsTracker {
  private static instance: StatsTracker;

  private totalConnections = 0;
  private activeConnections = 0;
  private idleConnections = 0;
  private orgStats: Map<string, OrgStats> = new Map();

  static getInstance(): StatsTracker {
    if (!StatsTracker.instance) {
      StatsTracker.instance = new StatsTracker();
    }
    return StatsTracker.instance;
  }

  // Called when user connects
  onConnect(organizationId: string): void {
    this.totalConnections++;
    this.activeConnections++;

    const org = this.orgStats.get(organizationId) || { total: 0, active: 0, idle: 0 };
    org.total++;
    org.active++;
    this.orgStats.set(organizationId, org);
  }

  // Called when user disconnects
  onDisconnect(organizationId: string, wasIdle: boolean): void {
    this.totalConnections--;

    if (wasIdle) {
      this.idleConnections--;
    } else {
      this.activeConnections--;
    }

    const org = this.orgStats.get(organizationId);
    if (org) {
      org.total--;
      if (wasIdle) {
        org.idle--;
      } else {
        org.active--;
      }

      if (org.total <= 0) {
        this.orgStats.delete(organizationId);
      }
    }
  }

  // Called when idle state changes
  onIdleChange(organizationId: string, isNowIdle: boolean): void {
    if (isNowIdle) {
      this.activeConnections--;
      this.idleConnections++;
    } else {
      this.activeConnections++;
      this.idleConnections--;
    }

    const org = this.orgStats.get(organizationId);
    if (org) {
      if (isNowIdle) {
        org.active--;
        org.idle++;
      } else {
        org.active++;
        org.idle--;
      }
    }
  }

  // O(1) - instant stats without any I/O
  getQuickStats(): {
    total: number;
    active: number;
    idle: number;
    organizations: number;
  } {
    return {
      total: this.totalConnections,
      active: this.activeConnections,
      idle: this.idleConnections,
      organizations: this.orgStats.size,
    };
  }

  getOrgStats(): Map<string, OrgStats> {
    return new Map(this.orgStats);
  }

  // For debugging
  reset(): void {
    this.totalConnections = 0;
    this.activeConnections = 0;
    this.idleConnections = 0;
    this.orgStats.clear();
  }
}

export const statsTracker = StatsTracker.getInstance();
