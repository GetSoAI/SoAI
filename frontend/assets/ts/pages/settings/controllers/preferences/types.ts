/* SoAI - Settings page preferences contracts [frontend/assets/ts/pages/settings/controllers/preferences/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConfigurationManager } from '@core/configurationManager.ts';
import type { OcrLanguage } from '@core/api/contracts/ocrLanguageContracts.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import type { LanguageEntryWithCountryCode } from '@core/languageservice/types.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageResourcesOwnerHost } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageFeedbackOwnerHost } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import type { UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';
interface PreferencesLanguageService {
    getLanguage: () => string;
    setLanguage: (lang: string) => Promise<void>;
    getAvailableLanguages: () => ReadonlyArray<LanguageEntryWithCountryCode>;
}

interface PreferencesManagerHost extends PageDomOwnerHost, PageResourcesOwnerHost, PageFeedbackOwnerHost {
    createConfigurationManager: () => ConfigurationManager;
    getCurrentUserId: () => number | null;
    isDestroyed: () => boolean;
    loadOcrLanguages: (signal: AbortSignal) => Promise<readonly OcrLanguage[]>;
    loadPreferences: (signal: AbortSignal) => Promise<JsonObject>;
    saveOcrPreference: (code: string, intendedUserId: number, signal: AbortSignal) => Promise<JsonObject>;
    syncManualDirtyField: (key: string, modified: boolean, valid: boolean) => void;
    notifySaveChanged: () => void;
    languageService: PreferencesLanguageService;
    getUiPrefValue: (key: UiPreferenceKey) => JsonValue | null | undefined;
    setUiPrefValue: (key: UiPreferenceKey, value: JsonValue | null | undefined) => void;
    filterSettings: () => void;
}

interface PreferencesManagerDependencies {
    host: PreferencesManagerHost;
}

export type { PreferencesLanguageService, PreferencesManagerDependencies, PreferencesManagerHost };
