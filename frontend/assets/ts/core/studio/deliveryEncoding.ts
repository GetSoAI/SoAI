/* SoAI - Studio output encoding contract [frontend/assets/ts/core/studio/deliveryEncoding.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isFiniteInteger } from '@core/typeGuards.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type StudioDeliveryFormat = 'default' | 'jpeg' | 'png' | 'webp';
const STUDIO_DELIVERY_FORMATS: readonly StudioDeliveryFormat[] = ['default', 'jpeg', 'png', 'webp'];
type StudioOutputEncoding = { format: 'default' } | { format: Exclude<StudioDeliveryFormat, 'default'>; quality: number };

const DEFAULT_STUDIO_OUTPUT_QUALITY = 9;
const isStudioDeliveryFormat = (value: JsonValue | undefined): value is StudioDeliveryFormat => STUDIO_DELIVERY_FORMATS.some((format) => format === value);
const isStudioDeliveryQuality = (value: JsonValue | undefined): value is number => isFiniteInteger(value) && value >= 1 && value <= 10;
const isStudioOutputEncoding = (value: JsonValue | undefined): value is StudioOutputEncoding => {
    if (!isJsonObject(value)) return false;
    const { format, quality } = value;
    return format === 'default' ? Object.keys(value).length === 1 : isStudioDeliveryFormat(format) && isStudioDeliveryQuality(quality) && Object.keys(value).length === 2;
};

export { DEFAULT_STUDIO_OUTPUT_QUALITY, STUDIO_DELIVERY_FORMATS, isStudioDeliveryFormat, isStudioDeliveryQuality, isStudioOutputEncoding };
export type { StudioDeliveryFormat, StudioOutputEncoding };
