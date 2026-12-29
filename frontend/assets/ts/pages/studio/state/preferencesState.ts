/* SoAI - Studio per-user preferences and remembered mode and model [frontend/assets/ts/pages/studio/state/preferencesState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { DEFAULT_STUDIO_OUTPUT_QUALITY, isStudioOutputEncoding } from '@core/studio/deliveryEncoding.ts';
import { isStudioImageBackdrop } from '@core/api/contracts/studioPresetContracts.ts';
import { errorHandler } from '@core/errorHandler.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import { isBoolean, isNonEmptyString } from '@core/typeGuards.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isStudioMode, type StudioMode, type StudioPreferences } from '@pages/studio/contracts/sessionDomain.ts';

const STUDIO_PREFERENCES_STORAGE_KEY = 'studio_preferences';
const STUDIO_LAST_MODE_STORAGE_KEY = 'studio_last_mode';
const STUDIO_LAST_MODEL_STORAGE_KEY = 'studio_last_model';
const STUDIO_PREFERENCES_VERSION = 1;

type StudioPreferencesLoad = Readonly<{ preferences: StudioPreferences; corrupt: boolean }>;

type StudioPreferenceStorage = Pick<StorageService, 'get' | 'set'>;

const DEFAULT_STUDIO_PREFERENCES = Object.freeze<StudioPreferences>({ imageBackdrop: 'blurred', showUpscaleOriginals: false, enterGenerates: false, rememberMode: true, showClearButton: true, outputEncoding: { format: 'jpeg', quality: DEFAULT_STUDIO_OUTPUT_QUALITY } });

const LEGACY_FIELDS = ['version', 'image_backdrop', 'show_upscale_originals', 'enter_generates', 'remember_mode'];
const PREFERENCE_FIELDS = [...LEGACY_FIELDS, 'show_clear_button', 'output_encoding'];

class StudioPreferencesCorruptError extends Error {
    constructor(message: string) {
        super(message);
        this.name = 'StudioPreferencesCorruptError';
    }
}

const requireBoolean = (record: JsonObject, key: string): boolean => {
    const value = record[key];
    if (!isBoolean(value)) throw new StudioPreferencesCorruptError(`Studio preferences ${key} is invalid`);
    return value;
};

const decodeStudioPreferences = (value: JsonValue, legacy = true): StudioPreferences => {
    if (!isJsonObject(value)) throw new StudioPreferencesCorruptError('Studio preferences payload must be an object');
    const fields = legacy ? LEGACY_FIELDS : PREFERENCE_FIELDS;
    if (Object.keys(value).some((key) => !fields.includes(key)) || value['version'] !== STUDIO_PREFERENCES_VERSION) throw new StudioPreferencesCorruptError('Studio preferences version or fields are invalid');
    const imageBackdrop = value['image_backdrop'];
    if (!isStudioImageBackdrop(imageBackdrop)) throw new StudioPreferencesCorruptError('Studio preferences image_backdrop is invalid');
    const encoding = value['output_encoding'];
    const defaults = DEFAULT_STUDIO_PREFERENCES;
    if ((!legacy || encoding !== undefined) && !isStudioOutputEncoding(encoding)) throw new StudioPreferencesCorruptError('Studio output encoding is invalid');
    return { outputEncoding: isStudioOutputEncoding(encoding) ? encoding : defaults.outputEncoding, showClearButton: legacy && value['show_clear_button'] === undefined ? defaults.showClearButton : requireBoolean(value, 'show_clear_button'), imageBackdrop, showUpscaleOriginals: requireBoolean(value, 'show_upscale_originals'), enterGenerates: requireBoolean(value, 'enter_generates'), rememberMode: requireBoolean(value, 'remember_mode') };
};

const studioPreferenceFields = (preferences: StudioPreferences): JsonObject => ({
    'image_backdrop': preferences.imageBackdrop,
    'show_upscale_originals': preferences.showUpscaleOriginals,
    'enter_generates': preferences.enterGenerates,
    'remember_mode': preferences.rememberMode,
    'show_clear_button': preferences.showClearButton,
    'output_encoding': preferences.outputEncoding
});

const serializeStudioPreferences = (preferences: StudioPreferences): JsonObject => {
    const record = { version: STUDIO_PREFERENCES_VERSION, ...studioPreferenceFields(preferences) };
    decodeStudioPreferences(record, false);
    return record;
};

const loadStudioPreferences = (storage: StudioPreferenceStorage & Partial<Pick<StorageService, 'readStudioConfiguration'>>): StudioPreferencesLoad => {
    const current = storage.readStudioConfiguration?.();
    const stored = current === undefined ? storage.get(STUDIO_PREFERENCES_STORAGE_KEY, null) : current;
    if (stored === null && current === undefined) return { preferences: DEFAULT_STUDIO_PREFERENCES, corrupt: false };
    try {
        return { preferences: decodeStudioPreferences(stored, current === undefined), corrupt: false };
    } catch (error) {
        if (!(error instanceof StudioPreferencesCorruptError)) throw error;
        errorHandler.warn('StudioPreferences', 'Stored Studio preferences are unreadable; using defaults until they are saved or reset', error);
        return { preferences: DEFAULT_STUDIO_PREFERENCES, corrupt: true };
    }
};

const resolveInitialStudioMode = (storage: StudioPreferenceStorage, preferences: StudioPreferences): StudioMode => {
    if (!preferences.rememberMode) return 'create';
    const stored = storage.get(STUDIO_LAST_MODE_STORAGE_KEY, null);
    return isStudioMode(stored) ? stored : 'create';
};

const rememberStudioMode = (storage: StudioPreferenceStorage, preferences: StudioPreferences, mode: StudioMode): void => {
    if (preferences.rememberMode && storage.get(STUDIO_LAST_MODE_STORAGE_KEY, null) !== mode) storage.set(STUDIO_LAST_MODE_STORAGE_KEY, mode);
};

const lastStudioModel = (storage: StudioPreferenceStorage): string | null => {
    const stored = storage.get(STUDIO_LAST_MODEL_STORAGE_KEY, null);
    return isNonEmptyString(stored) ? stored : null;
};

const rememberStudioModel = (storage: StudioPreferenceStorage, model: string): void => {
    if (lastStudioModel(storage) !== model) storage.set(STUDIO_LAST_MODEL_STORAGE_KEY, model);
};

export { DEFAULT_STUDIO_PREFERENCES, decodeStudioPreferences, lastStudioModel, loadStudioPreferences, rememberStudioMode, rememberStudioModel, resolveInitialStudioMode, serializeStudioPreferences, studioPreferenceFields, StudioPreferencesCorruptError, STUDIO_LAST_MODE_STORAGE_KEY, STUDIO_LAST_MODEL_STORAGE_KEY, STUDIO_PREFERENCES_STORAGE_KEY };
export type { StudioPreferencesLoad, StudioPreferenceStorage };
