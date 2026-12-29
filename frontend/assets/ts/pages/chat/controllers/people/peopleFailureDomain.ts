/* SoAI - Private chat failure scope and recovery labels [frontend/assets/ts/pages/chat/controllers/people/peopleFailureDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { extractErrorCode } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveHandledOperationCause } from '@core/operationErrorNotifier.ts';

type PeopleOperation = 'thread' | 'history' | 'draft' | 'attachment' | 'send';

const peopleAccessLost = (error: Error): boolean => (error instanceof APIError && (error.status === 401 || error.status === 403)) || ['forbidden_error', 'authentication_error', 'security_error'].includes(extractErrorCode(error) ?? '');

const peopleFailureMessage = (error: Error, operation: PeopleOperation): string | null => {
    const status = error instanceof APIError ? error.status : null;
    const missing = status === 404 || extractErrorCode(error) === 'not_found_error';
    if (peopleAccessLost(error) || (missing && operation === 'thread')) return null;
    if (missing && (operation === 'attachment' || operation === 'draft')) return i18n.t('chat.attachments.unavailableReupload');
    const cause = resolveHandledOperationCause(error);
    if (cause) return cause;
    if (operation === 'attachment') return i18n.t('chat.attachments.status.error');
    if (operation === 'draft') return i18n.t('common.unsavedChangesTitle');
    if (operation === 'send') return i18n.t('chat.people.failed');
    return i18n.t('chat.errors.conversationLoadFailed');
};

export { peopleAccessLost, peopleFailureMessage };
export type { PeopleOperation };
