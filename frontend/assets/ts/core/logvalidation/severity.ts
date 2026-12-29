/* SoAI - Canonical log severity normalization and comparison [frontend/assets/ts/core/logvalidation/severity.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedUpper } from '@core/normalize.ts';

type LogLevel = 'TRACE' | 'DEBUG' | 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';
const LOG_LEVELS: readonly LogLevel[] = Object.freeze(['TRACE', 'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']);
type LogLevelFilter = 'DEFAULT' | LogLevel;
const LOG_LEVEL_FILTERS: readonly LogLevelFilter[] = Object.freeze(['DEFAULT', ...LOG_LEVELS]);

const normalizeLogLevel = (level: string): LogLevel | null => {
    const normalized = toTrimmedUpper(level);
    if (normalized === 'WARN') return 'WARNING';
    if (normalized === 'FATAL') return 'CRITICAL';
    return LOG_LEVELS.find((candidate) => candidate === normalized) ?? null;
};

const meetsMinimumLogLevel = (level: string, minimum: LogLevel): boolean => {
    const normalized = normalizeLogLevel(level);
    if (normalized === null) throw new Error('Log severity must be supported');
    return LOG_LEVELS.indexOf(normalized) >= LOG_LEVELS.indexOf(minimum);
};

export { LOG_LEVELS, LOG_LEVEL_FILTERS, normalizeLogLevel, meetsMinimumLogLevel };
export type { LogLevel, LogLevelFilter };
