/* SoAI - Studio controller host contract [frontend/assets/ts/pages/studio/contracts/hostDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClient } from '@core/api/service.ts';
import type { PageFeedback } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import type { StudioUiRefs } from '@pages/studio/types.ts';

export type StudioFeedback = Pick<PageFeedback, 'success' | 'info' | 'warning' | 'error' | 'handle'>;

export interface StudioPageHost {
    readonly state: StudioSessionState;
    readonly ui: StudioUiRefs;
    readonly documentRef: Document;
    readonly api: Pick<ApiClient, 'studio' | 'fileExplorer' | 'translation'>;
    readonly preferencesApi: Pick<ApiClient['webui']['preferences'], 'get' | 'update'>;
    readonly owner: PresentationOwner;
    readonly feedback: StudioFeedback;
    readonly storage: StorageService;
    readonly isMac: boolean;
    signal(): AbortSignal;
    isCurrent(): boolean;
    canMutate(): boolean;
    announce(text: string): void;
    run(label: string, task: (signal: AbortSignal) => Promise<void>): void;
    setTimer(callback: () => void, delay: number): number | null;
    clearTimer(timerId: number | null): void;
    frame(callback: () => void): void;
    listen(target: EventTarget, type: string, listener: (event: Event) => void, options?: AddEventListenerOptions): () => void;
    navigate(route: string, parameters?: Record<string, string>): void;
    confirm(options: { title: string; message: string; confirmText: string; cancelText?: string; variant: 'info' | 'warning' | 'danger' | 'delete'; confirmVariant?: string; irreversible?: boolean }): Promise<boolean>;
}
