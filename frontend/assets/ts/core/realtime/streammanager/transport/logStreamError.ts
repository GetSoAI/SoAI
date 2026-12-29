/* SoAI - Log subscription failure classification [frontend/assets/ts/core/realtime/streammanager/transport/logStreamError.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const resolveLogStreamErrorRecovery = (code: string | null | undefined): 'retry' | 'stop' => (code === 'service_unavailable' || code === 'server_error' ? 'retry' : 'stop');

class LogStreamError extends Error {
    readonly recovery: 'retry' | 'stop' | 'await-connection';
    readonly code: string | null;
    readonly traceId: string | null;

    constructor(message: string, recovery: 'retry' | 'stop' | 'await-connection', traceId: string | null = null, code: string | null = null, cause?: Error) {
        super(message, { cause });
        this.name = 'LogStreamError';
        this.recovery = recovery;
        this.traceId = traceId;
        this.code = code;
    }
}

export { LogStreamError, resolveLogStreamErrorRecovery };
