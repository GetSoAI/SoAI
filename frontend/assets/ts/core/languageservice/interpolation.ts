/* SoAI - Translation placeholder interpolation with bidirectional isolation [frontend/assets/ts/core/languageservice/interpolation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasRtlScriptLetters } from '@core/localization/textDirection.ts';
import type { JsonRecord } from '@core/types/jsonValues.ts';

const interpolateTranslation = (template: string, parameters: JsonRecord, direction: 'ltr' | 'rtl'): string => {
    if (!Object.keys(parameters).length) {
        return template;
    }
    const isolateValues = direction === 'rtl' && hasRtlScriptLetters(template);
    return template.replace(/\{(\w+)\}/g, (match, key: string) => {
        if (!(key in parameters)) return match;
        const value = String(parameters[key]);
        return isolateValues ? `\u2068${value}\u2069` : value;
    });
};

export { interpolateTranslation };
