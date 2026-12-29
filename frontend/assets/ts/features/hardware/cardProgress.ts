/* SoAI - Quantized hardware card progress fill [frontend/assets/ts/features/hardware/cardProgress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clampPercent } from '@core/primitives/clampNumber.ts';

const FILL_STEP_SIZE = 5;

const resolveHardwareFillStep = (value: number): string => {
    const percent = clampPercent(value);
    return percent === 0 ? '0' : String(Math.max(FILL_STEP_SIZE, Math.round(percent / FILL_STEP_SIZE) * FILL_STEP_SIZE));
};

export { resolveHardwareFillStep };
