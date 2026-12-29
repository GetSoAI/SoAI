/* SoAI - Model detail page contract boundary parameter types [frontend/assets/ts/pages/modeldetail/contracts/parameterTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import type { NamedParameter, ParameterCategory } from '@core/models/modelParameterTypes.ts';

type ParameterView = 'all' | 'customized' | 'unsaved';
type ParameterGroup = 'startup' | 'inference';

interface ParameterTemplateOptions {
    categories?: Record<string, ParameterCategory> | undefined;
    icons: Record<string, TrustedHtml>;
    isCustomized: (parameter: string | NamedParameter) => boolean;
    describeArray?: (itemType?: string) => string;
    formatGroupLabel?: (group?: string) => string;
}

interface ParameterTemplateContext {
    categories?: Record<string, ParameterCategory> | undefined;
    icons: Record<string, TrustedHtml>;
    isCustomized: (parameter: string | NamedParameter) => boolean;
    describeArray: (itemType?: string) => string;
    formatGroupLabel: (group?: string) => string;
}

export type { ParameterTemplateContext, ParameterTemplateOptions, ParameterGroup, ParameterView };
