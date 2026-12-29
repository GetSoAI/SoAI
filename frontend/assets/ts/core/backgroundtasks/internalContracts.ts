/* SoAI - Shared background tasks internal contracts [frontend/assets/ts/core/backgroundtasks/internalContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PollingLoopHandle } from '@core/concurrency/pollingLoop.ts';
import type { WallpaperMedia } from '@core/theme/wallpaperMedia.ts';

type BackgroundSelection = { type: 'none' } | { type: 'wallpaper'; url: string; media: WallpaperMedia } | { type: 'solid'; color: string };

interface BackgroundTasksRuntime {
    contentReadiness: PollingLoopHandle | null;
    animationTimerId: ReturnType<typeof setTimeout> | null;
    selection: BackgroundSelection;
    initialized: boolean;
    animationShown: boolean;
    excludedRoutes: Set<string>;
    navigationUnsubscribe: (() => void) | null;
    releasePlaybackPolicy: (() => void) | null;
}

interface BackgroundTasksInitializationOptions {
    force?: boolean | undefined;
    signal?: AbortSignal | undefined;
}

export type { BackgroundTasksInitializationOptions, BackgroundTasksRuntime };
