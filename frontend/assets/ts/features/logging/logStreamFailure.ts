/* SoAI - Localized log stream failure presentation [frontend/assets/ts/features/logging/logStreamFailure.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { LogStreamEvent } from '@features/logging/logstreamservice/types.ts';
import { resolveLogStreamErrorRecovery } from '@core/realtime/streammanager/transport/logStreamError.ts';

const shouldPresentTerminalLogFailure = (event: LogStreamEvent): event is Extract<LogStreamEvent, { type: 'connection' }> => event.type === 'connection' && event.status === 'error' && (event.recovery ?? (event.code ? resolveLogStreamErrorRecovery(event.code) : 'retry')) === 'stop';

const getLogStreamFailureMessage = (code?: string, traceId?: string): string => {
    const message = code === 'feature_disabled' ? i18n.t('logs.errors.streamDisabled') : code === 'forbidden_error' ? i18n.t('logs.errors.streamForbidden') : code === 'service_unavailable' || code === 'not_found_error' ? i18n.t('logs.errors.streamUnavailable') : i18n.t('logs.errors.transition');
    return traceId ? `${message} ${i18n.t('app.errors.reference', { reference: traceId })}` : message;
};

export { getLogStreamFailureMessage, shouldPresentTerminalLogFailure };
