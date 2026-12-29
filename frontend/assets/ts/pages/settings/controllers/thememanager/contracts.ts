/* SoAI - Settings page theme manager contracts [frontend/assets/ts/pages/settings/controllers/thememanager/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import type { ToggleLabelState } from '@core/toggleSwitch.ts';
import type { WallpaperDownloadResponse, WallpaperInfoResponse, WallpaperUploadResponse } from '@core/api/contracts/wallpaperContracts.ts';
import type { StorageService } from '@features/settings/public.ts';
import type { WallpaperMetadata } from '@core/settings/contracts.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageResourcesOwnerHost } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageFeedbackOwnerHost } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import type { UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';
import type { WallpaperPresence } from '@pages/settings/controllers/thememanager/wallpaperPresenceState.ts';

interface ThemeManagerDependencies {
    host: ThemeManagerHost;
    canManageSolidBackground: boolean;
    getGrantedActions: () => ReadonlySet<string>;
    updatePreferenceToggleLabel: (element: Element, enabled?: boolean) => void;
}

interface CurrentWallpaper {
    url: string;
    metadata: WallpaperMetadata | null;
}

interface UiPreferenceDraftPort {
    get: (key: UiPreferenceKey) => JsonValue | null | undefined;
    set: (key: UiPreferenceKey, value: JsonValue | null | undefined) => void;
    commit: (key: UiPreferenceKey, value: JsonValue) => void;
    onChange: (listener: () => void) => () => void;
}

interface ThemeManagerHost extends PageDomOwnerHost, PageResourcesOwnerHost, PageFeedbackOwnerHost {
    canManageWallpaper: () => boolean;
    uploadWallpaper: (file: File) => Promise<WallpaperUploadResponse>;
    downloadWallpaper: (url: string) => Promise<WallpaperDownloadResponse>;
    deleteWallpaper: () => Promise<void>;
    getWallpaperStatus: (signal?: AbortSignal) => Promise<WallpaperInfoResponse>;
    storage: StorageService;
    uiPrefs: UiPreferenceDraftPort;
    runWithBoundary: <T>(name: string, task: () => Promise<T> | T) => Promise<T>;
    getCurrentWallpaper: () => CurrentWallpaper | null;
    getWallpaperPresence: () => WallpaperPresence;
    setCurrentWallpaper: (wallpaper: CurrentWallpaper | null) => void;
    getCurrentSolidBackground: () => string | null;
    setCurrentSolidBackground: (value: string | null) => void;
    applyWallpaperOverlay: (value: string) => void;
    scheduleWallpaperRefresh: () => void;
    filterSettings: () => void;
}

type AddThemeManagerCleanup = (cleanup: () => void) => void;

type RunDetachedWithBoundary = (operationName: string, task: () => Promise<void>) => void;

interface ThemeViewContext {
    host: ThemeManagerHost;
    canManageSolidBackground: boolean;
    canManageWallpaper: boolean;
    wallpaperPresence: WallpaperPresence;
    grantedActions: ReadonlySet<string>;
    getPreferenceStateLabels: () => ToggleLabelState;
}

export type { AddThemeManagerCleanup, CurrentWallpaper, RunDetachedWithBoundary, ThemeManagerDependencies, ThemeManagerHost, ThemeViewContext, UiPreferenceDraftPort };
