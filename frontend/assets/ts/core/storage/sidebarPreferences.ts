/* SoAI - Sidebar opt-in preference boundaries [frontend/assets/ts/core/storage/sidebarPreferences.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isBoolean } from '@core/typeGuards.ts';

const SIDEBAR_OPTIONAL_PAGES = ['updates', 'search', 'translate'];
const DEFAULT_HIDDEN_SIDEBAR_PAGES = ['settings', 'about', 'logs', ...SIDEBAR_OPTIONAL_PAGES];

const resolveSidebarHiddenPages = (hiddenPages: readonly string[], visibility: JsonValue | undefined, retainedHiddenPages: readonly string[] = DEFAULT_HIDDEN_SIDEBAR_PAGES): string[] => {
    if (visibility !== undefined && !isJsonObject(visibility)) throw new TypeError('Sidebar opt-in visibility must be an object');
    const hidden = new Set(hiddenPages);
    for (const page of SIDEBAR_OPTIONAL_PAGES) {
        const visible = visibility?.[page];
        if (visible !== undefined && !isBoolean(visible)) throw new TypeError('Sidebar opt-in visibility must contain booleans');
        if (visible ?? !retainedHiddenPages.includes(page)) hidden.delete(page);
        else hidden.add(page);
    }
    return [...hidden];
};

const serializeSidebarOptionalVisibility = (hiddenPages: readonly string[]): JsonObject => Object.fromEntries(SIDEBAR_OPTIONAL_PAGES.map((page) => [page, !hiddenPages.includes(page)]));

export { DEFAULT_HIDDEN_SIDEBAR_PAGES, resolveSidebarHiddenPages, serializeSidebarOptionalVisibility };
