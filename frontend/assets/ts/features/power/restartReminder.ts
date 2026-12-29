/* SoAI - Power restart reminder policy [frontend/assets/ts/features/power/restartReminder.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { RestartTargetAction } from '@core/restartStateGateway.ts';
import { isPowerActionId } from '@features/power/actionDefinitions.ts';
import type { PowerActionId } from '@features/power/actions.ts';

const CLEAR_RESTART_REMINDER_ACTIONS: ReadonlySet<PowerActionId> = new Set(['restartApplication', 'shutdownApplication', 'shutdownSystem', 'rebootSystem']);

const shouldClearRestartReminder = (actionKey: string, target: RestartTargetAction | null): boolean => {
    const normalized = actionKey.trim();
    if (!normalized) {
        return false;
    }
    if (!isPowerActionId(normalized)) {
        return false;
    }
    if (target === 'rebootSystem') return normalized === 'shutdownSystem' || normalized === 'rebootSystem';
    return CLEAR_RESTART_REMINDER_ACTIONS.has(normalized);
};

export { shouldClearRestartReminder };
