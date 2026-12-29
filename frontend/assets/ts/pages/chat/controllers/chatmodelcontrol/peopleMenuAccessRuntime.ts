/* SoAI - People menu access, directory fences and revocation watch [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/peopleMenuAccessRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasWebuiAction } from '@core/access/webuiPermissions.ts';
import type { PeopleFences } from '@core/api/contracts/peopleChat.ts';
import { getStreamResources, getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import { PEOPLE_CHAT } from '@core/realtime/streammanager/resources/ids.ts';

interface PeopleMenuAccess {
    allowed(signal: AbortSignal): Promise<boolean>;
    fences(): PeopleFences | null;
    watch(changed: (revoked: boolean) => void): () => void;
}

const createPeopleMenuAccess = (): PeopleMenuAccess => ({
    allowed: async (signal: AbortSignal) => hasWebuiAction('PEOPLE_CHAT', { signal }),
    fences: () => getStreamResources().getResource(PEOPLE_CHAT),
    watch: (changed: (revoked: boolean) => void) =>
        getStreamSubscriptions().subscribeResourceState(
            PEOPLE_CHAT,
            (snapshot) => {
                if (snapshot.authoritativeReason === 'library-access-denied' || snapshot.status === 'disconnected') changed(true);
                else if (snapshot.status === 'ready') changed(false);
            },
            { ensureStart: false, immediate: false }
        )
});

export { createPeopleMenuAccess };
