/* SoAI - Shared log entry row rendering [frontend/assets/ts/features/logging/logEntryRendering.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveCheckerboardClass } from '@core/dom/checkerboardAssignment.ts';
import { requireDocument } from '@core/environment/public.ts';
import { formatUtcLogTimestamp } from '@core/localization/public.ts';
import type { LogEntry } from '@core/logvalidation/types.ts';
import { setLogEntryClipboardText } from '@features/logging/logClipboard.ts';
import { normalizeLogMessage } from '@features/logging/logMessage.ts';

const renderLogEntryRow = (entry: LogEntry, sequence: number, display: Pick<LogEntry, 'component' | 'level' | 'timestamp'>): HTMLDivElement => {
    const doc = requireDocument();
    const row = doc.createElement('div');
    row.className = 'log-entry';
    row.dataset['level'] = display.level;
    row.dataset['component'] = display.component;
    setLogEntryClipboardText(row, entry);

    const timestamp = doc.createElement('span');
    timestamp.className = 'log-timestamp';
    timestamp.textContent = formatUtcLogTimestamp(display.timestamp);

    const component = doc.createElement('span');
    component.className = 'log-component';
    component.textContent = display.component;

    const level = doc.createElement('span');
    level.className = 'log-level';
    level.dataset['level'] = display.level;
    level.textContent = display.level;

    const message = doc.createElement('span');
    message.className = `log-message ${resolveCheckerboardClass(sequence)}`;
    message.append(doc.createTextNode(normalizeLogMessage(entry)));

    row.append(timestamp, component, level, message);
    return row;
};

export { renderLogEntryRow };
