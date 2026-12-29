/* SoAI - Shared frontend error handler [frontend/assets/ts/core/errorHandler.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setTelemetryFailureReporter, telemetry } from '@core/telemetry/service.ts';
import { isArray, isObject, isThenable, isString } from '@core/typeGuards.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { TelemetryFields, TelemetryValue } from '@core/telemetry/contracts.ts';

type Severity = 'debug' | 'info' | 'warn' | 'error' | 'fatal';
type ErrorHandlerResult = ErrorHandlerValue | Promise<ErrorHandlerValue>;
type ErrorHandlerFunction = (...inputArguments: ErrorHandlerValue[]) => ErrorHandlerResult;
type ErrorHandlerValue = TelemetryValue | ErrorHandlerFunction;

interface EmitOptions {
    stage?: string;
    duration?: number;
    context?: TelemetryFields;
    tags?: string[];
    attempt?: number;
    maxAttempts?: number;
    queueDepth?: number;
}

interface TelemetryPayload {
    severity: Severity;
    module: string;
    message: string;
    data: TelemetryValue;
    stage?: string | undefined;
    duration?: number | undefined;
    context?: TelemetryFields | undefined;
    tags?: string[] | undefined;
    attempt?: number | undefined;
    maxAttempts?: number | undefined;
    queueDepth?: number | undefined;
}

interface HandleErrorOptions {
    module?: string;
    context?: string;
}

type ExecutableFunction = ErrorHandlerFunction;

const emit = (severity: Severity, module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void => {
    const payload: TelemetryPayload = {
        severity,
        module: isString(module) && module ? module : 'Unknown',
        message: isString(message) ? message : '',
        data
    };
    if (isString(options.stage) && options.stage) {
        payload.stage = options.stage;
    }
    if (Number.isFinite(options.duration)) {
        payload.duration = options.duration;
    }
    if (options.context && isObject(options.context)) {
        payload.context = { ...options.context };
    }
    if (isArray(options.tags)) {
        payload.tags = options.tags;
    }
    if (Number.isFinite(options.attempt)) {
        payload.attempt = options.attempt;
    }
    if (Number.isFinite(options.maxAttempts)) {
        payload.maxAttempts = options.maxAttempts;
    }
    if (Number.isFinite(options.queueDepth)) {
        payload.queueDepth = options.queueDepth;
    }
    telemetry.emit(payload);
};

const handleExecution = (functionValue: ExecutableFunction, module: string, context: string, inputArguments: ErrorHandlerValue[]): ErrorHandlerResult => {
    try {
        const result = functionValue(...inputArguments);
        if (isThenable(result)) {
            const monitorExecution = async (): Promise<ErrorHandlerValue> => {
                try {
                    return await result;
                } catch (error) {
                    const runtimeError = ensureError(error);
                    emit('error', module, `${context}: ${runtimeError.message || 'Unknown error'}`, runtimeError);
                    throw runtimeError;
                }
            };
            return monitorExecution();
        }
        return result;
    } catch (error) {
        const runtimeError = ensureError(error);
        emit('error', module, `${context}: ${runtimeError.message || 'Unknown error'}`, runtimeError);
        throw runtimeError;
    }
};

let failureReporterInitialized = false;

const ensureFailureReporter = (): void => {
    if (!failureReporterInitialized) {
        failureReporterInitialized = true;
        setTelemetryFailureReporter((context: string, error: Error) => {
            const consoleRef = globalThis.console;
            if (consoleRef?.warn) {
                consoleRef.warn('[Telemetry]', context, error);
            }
        });
    }
};

class ErrorHandler {
    initialized: boolean;

    constructor() {
        this.initialized = false;
    }

    debug(module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void {
        ensureFailureReporter();
        emit('debug', module, message, data, options);
    }

    info(module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void {
        ensureFailureReporter();
        emit('info', module, message, data, options);
    }

    warn(module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void {
        ensureFailureReporter();
        emit('warn', module, message, data, options);
    }

    error(module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void {
        ensureFailureReporter();
        emit('error', module, message, data, options);
    }

    fatal(module: string, message: string, data: TelemetryValue = null, options: EmitOptions = {}): void {
        ensureFailureReporter();
        emit('fatal', module, message, data, options);
    }

    safeExecute(functionValue: ExecutableFunction, module: string = 'Unknown', ...inputArguments: ErrorHandlerValue[]): ErrorHandlerResult {
        ensureFailureReporter();
        return handleExecution(functionValue, module, 'Execution failed', inputArguments);
    }

    handleError(error: Error | null, options: HandleErrorOptions = {}): void {
        ensureFailureReporter();
        const module = options.module || options.context || 'Unknown';
        const message = error?.message || 'Unknown error';
        const emitOptions: EmitOptions = {};
        if (options.context) {
            emitOptions.context = { contextName: options.context };
        }
        emit('error', module, message, error, emitOptions);
    }
}

const errorHandler = new ErrorHandler();

export { ErrorHandler, errorHandler };

export type { Severity, EmitOptions, TelemetryPayload, HandleErrorOptions };
