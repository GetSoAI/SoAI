/* SoAI - Shared model parameter contracts [frontend/assets/ts/core/models/modelParameterTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import type { ImageModelDescriptor, ImageOperation } from '@core/api/contracts/imageModelContracts.ts';

type ParameterValue = JsonValue;

type ParameterType = 'string' | 'integer' | 'float' | 'boolean' | 'array' | 'object' | (string & {});

type ParameterDefinition = {
    displayName?: string | undefined;
    category?: string | undefined;
    group?: string | undefined;
    description?: string | undefined;
    aliases?: string[] | undefined;
    linkedParameterName?: string | undefined;
    isStandardizedAlias?: boolean | undefined;
    requiresReload?: boolean | undefined;
    semanticRole?: string | undefined;
    requestOverridable?: boolean | undefined;
    default?: ParameterValue;
    requestDefaults?: JsonObject | undefined;
    hasDefault?: boolean | undefined;
    type?: ParameterType | undefined;
    itemType?: string | undefined;
    minimum?: number | undefined;
    maximum?: number | undefined;
    numericStringMinimum?: number | undefined;
    numericStringMaximum?: number | undefined;
    valueCount?: number | undefined;
    choices?: ParameterValue[] | undefined;
};

type Parameter = {
    definition?: ParameterDefinition | undefined;
    currentValue?: ParameterValue | undefined;
    isCustom?: boolean | undefined;
    hasDefault?: boolean | undefined;
};

type ParameterCategoryDefinition = {
    title?: string | undefined;
    description?: string | undefined;
};

type ParameterCategory = string | ParameterCategoryDefinition;

type NamedParameter = Parameter & { key: string };

type ParameterCollection = Record<string, Parameter>;

type ImageParameterProfile = Readonly<{
    operation: ImageOperation;
    fingerprint: string;
    definitions: Readonly<Record<string, ParameterDefinition>>;
    values: Readonly<JsonObject>;
}>;

type ParametersPayload = {
    universalId?: string | undefined;
    plugin?: string | undefined;
    sourceModelId?: string | undefined;
    parameterVersion?: number | undefined;
    parameters?: ParameterCollection | undefined;
    categories?: Record<string, ParameterCategory> | undefined;
    imageParameterProfiles?: Readonly<Record<string, ImageParameterProfile>> | undefined;
    imageDescriptor?: ImageModelDescriptor | undefined;
    imageParameterError?: JsonObject | undefined;
};

export type { Parameter, ParameterCategory, ParameterCategoryDefinition, ParameterCollection, ParameterDefinition, ParameterType, ParameterValue, ParametersPayload, NamedParameter, ImageParameterProfile };
