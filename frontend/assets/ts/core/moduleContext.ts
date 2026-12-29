/* SoAI - Shared frontend module context [frontend/assets/ts/core/moduleContext.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createModuleLoggerFactory, createSafeInvoker, type LoggerOptions, type ModuleLoggerFactory, type SafeInvoker } from '@core/diagnostics.ts';
import type { TelemetryValue } from '@core/telemetry/contracts.ts';

type LogLevel = 'debug' | 'info' | 'warn' | 'error';
type ModuleLogger = (level: LogLevel, message: string, data?: TelemetryValue) => void;

let loggerFactory: ModuleLoggerFactory | null = null;

const getLoggerFactory = (): ModuleLoggerFactory => {
    if (loggerFactory === null) {
        loggerFactory = createModuleLoggerFactory();
    }
    return loggerFactory;
};

const createModuleLogger = (context: string, options: LoggerOptions = {}): ModuleLogger => getLoggerFactory()(context, options);

export { createModuleLogger, createSafeInvoker };

export type { LogLevel, ModuleLogger, SafeInvoker };
