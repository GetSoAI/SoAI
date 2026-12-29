/* SoAI - Studio configuration preference envelope [frontend/assets/ts/core/studio/configurationPreference.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';

const STUDIO_CONFIGURATION_FIELD = 'studio_configuration';

const readStudioConfiguration = (preferences: JsonValue | undefined): JsonValue | undefined => {
    const settings = isJsonObject(preferences) ? preferences['settings'] : undefined;
    return isJsonObject(settings) ? settings[STUDIO_CONFIGURATION_FIELD] : undefined;
};

export { STUDIO_CONFIGURATION_FIELD, readStudioConfiguration };
