/* SoAI - Logs page mappers [frontend/assets/ts/pages/logs/mappers/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { LogEntry } from '@core/logvalidation/types.ts';
import { renderLogEntryRow } from '@features/logging/public.ts';

const buildLogEntryNode = (entry: LogEntry, sequence: number): HTMLElement => {
    const level = String(entry.level || 'INFO')
        .trim()
        .toUpperCase();
    return renderLogEntryRow(entry, sequence, {
        level,
        component: String(entry.component ?? ''),
        timestamp: String(entry.timestamp ?? '')
    });
};

export { buildLogEntryNode };
