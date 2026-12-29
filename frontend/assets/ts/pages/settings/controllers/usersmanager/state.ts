/* SoAI - Settings page users manager state [frontend/assets/ts/pages/settings/controllers/usersmanager/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import { compareWebuiUserRevision } from '@core/users/userRevision.ts';
import { indexRecords } from '@pages/settings/controllers/usersmanager/recordWindowController.ts';

const createUserSnapshot = (users: WebuiUser[]) => {
    let adminCount = 0;
    const records = indexRecords(users, (user) => {
        if (!Number.isSafeInteger(user.id) || user.id <= 0) throw new Error('Invalid user identifier');
        if (user.isAdmin) adminCount++;
        return String(user.id);
    });
    return { ...records, users, totalUsers: users.length, adminCount };
};
type UserSnapshot = ReturnType<typeof createUserSnapshot>;
const isCurrentUser = (currentUserId: string | null, user: WebuiUser): boolean => currentUserId !== null && String(user.id) === currentUserId;
const shouldPreventAdminDemotion = (snapshot: UserSnapshot, userId: string): boolean => {
    const user = snapshot.lookup.get(userId);
    return !user || (user.isAdmin && snapshot.adminCount <= 1);
};
const shouldPreventUserDeletion = (snapshot: UserSnapshot, userId: string): boolean => snapshot.totalUsers <= 1 || shouldPreventAdminDemotion(snapshot, userId);

const reconcileMembership = (snapshot: UserSnapshot, users: WebuiUser[]): WebuiUser[] =>
    users.map((incoming) => {
        const current = snapshot.lookup.get(String(incoming.id));
        if (!current) return incoming;
        const decision = compareWebuiUserRevision(current, incoming);
        if (decision === 'integrity_error') throw new Error('User membership conflicts with the current identity revision.');
        return decision === 'stale' ? current : incoming;
    });

const mergeUserMutationResult = (users: readonly WebuiUser[], incoming: WebuiUser): WebuiUser[] =>
    users.map((current) => {
        if (current.id !== incoming.id) return current;
        const decision = compareWebuiUserRevision(current, incoming);
        if (decision === 'integrity_error') throw new Error('User mutation result conflicts with the current identity revision.');
        return decision === 'newer' ? incoming : current;
    });

export type { UserSnapshot };
export { createUserSnapshot, reconcileMembership, isCurrentUser, mergeUserMutationResult, shouldPreventAdminDemotion, shouldPreventUserDeletion };
