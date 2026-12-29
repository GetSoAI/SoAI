/* SoAI - Private draft and admission dependencies [frontend/assets/ts/features/chat/composerdraft/peopleComposerHost.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ComposerDraftManagerDependencies } from '@features/chat/composerdraft/composerDraftTypes.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';

export interface PeopleComposerHost {
    viewer: { id: number };
    owner: PageMountScope;
    threadId: string;
    api: PeopleEndpoints;
    signal: AbortSignal;
    input: HTMLTextAreaElement;
    send: HTMLButtonElement;
    removing?(): boolean;
    inputChanged(input: HTMLTextAreaElement): void;
    showNotification: ComposerDraftManagerDependencies['showNotification'];
    failed(error: Error): void;
    refresh(): Promise<void>;
}
