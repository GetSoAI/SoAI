/* SoAI - Studio output noise bounds [frontend/assets/ts/core/studio/noise.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isNonNegativeInteger } from '@core/typeGuards.ts';

const STUDIO_DEFAULT_NOISE_PERCENT = 1;
const STUDIO_MAX_NOISE_PERCENT = 100;

const isStudioNoisePercent = <Value>(value: Value): value is Extract<Value, number> => isNonNegativeInteger(value) && value <= STUDIO_MAX_NOISE_PERCENT;

export { isStudioNoisePercent, STUDIO_DEFAULT_NOISE_PERCENT, STUDIO_MAX_NOISE_PERCENT };
