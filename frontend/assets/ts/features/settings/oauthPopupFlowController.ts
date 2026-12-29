/* SoAI - OAuth popup flow controller [frontend/assets/ts/features/settings/oauthPopupFlowController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { OauthStatus } from '@core/api/contracts/oauthContracts.ts';
import { startPollingLoop, type PollingLoopHandle } from '@core/concurrency/pollingLoop.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { createDeferred } from '@core/runtime/deferred.ts';
import { securityApi } from '@core/security/public.ts';
import { minutesToMs } from '@core/time/durations.ts';
import { isTerminalSettingsOauthStatus } from '@features/settings/oauthValues.ts';

interface OAuthPopupResult {
    ok: boolean;
    oauthStatus: OauthStatus;
}

interface OAuthPopupFlowOptions {
    redirectUrl: string;
    pollStatus: () => Promise<OauthStatus>;
    logContext: string;
    startFailureMessage: string;
    statusFailureMessage: string;
}

const MAX_CONSECUTIVE_STATUS_FAILURES = 5;
const MAX_CONSECUTIVE_ATTENDED_POLLS = 5;

const openOauthPopupAndWait = async (options: OAuthPopupFlowOptions): Promise<OAuthPopupResult> => {
    const sanitizedUrl = securityApi.sanitizeAbsoluteHttpUrl(options.redirectUrl);
    if (!sanitizedUrl) {
        throw new Error(options.startFailureMessage);
    }
    window.open(sanitizedUrl, '_blank', 'popup=yes,width=600,height=700,noopener,noreferrer');
    const completion = createDeferred<OAuthPopupResult>();
    const resources = new ResourceTracker();
    let settled = false;
    let consecutiveStatusFailures = 0;
    let consecutiveAttendedPolls = 0;
    let pageLostFocus = false;
    let pollingHandle: PollingLoopHandle | null = null;
    const resolveCompletion = (result: OAuthPopupResult, context: string): void => {
        if (settled) {
            return;
        }
        settled = true;
        pollingHandle?.stop(`oauth-popup-${context}`);
        pollingHandle = null;
        resources.cleanup();
        completion.resolve(result);
    };
    const rejectCompletion = (error: Error, context: string): void => {
        if (settled) {
            return;
        }
        settled = true;
        pollingHandle?.stop(`oauth-popup-${context}`);
        pollingHandle = null;
        resources.cleanup();
        completion.reject(error);
    };
    const handleStatusFailure = (error: Error): 'continue' | 'stop' => {
        consecutiveStatusFailures += 1;
        errorHandler.warn(options.logContext, `OAuth status poll failed (${String(consecutiveStatusFailures)}/${String(MAX_CONSECUTIVE_STATUS_FAILURES)})`, error);
        if (consecutiveStatusFailures < MAX_CONSECUTIVE_STATUS_FAILURES) {
            return 'continue';
        }
        rejectCompletion(new Error(options.statusFailureMessage), 'poll-failed');
        return 'stop';
    };

    resources.setTimeout(() => {
        rejectCompletion(new Error(options.statusFailureMessage), 'timeout');
    }, minutesToMs(10));

    pollingHandle = startPollingLoop({
        label: 'settings-oauth-popup',
        intervalMs: 1000,
        initialDelayMs: 1000,
        run: async (): Promise<'continue' | 'stop'> => {
            const pageHasFocus = document.hasFocus();
            pageLostFocus ||= !pageHasFocus;
            consecutiveAttendedPolls = pageHasFocus ? consecutiveAttendedPolls + 1 : 0;
            let status: OauthStatus;
            try {
                status = await options.pollStatus();
            } catch (error) {
                return handleStatusFailure(ensureError(error));
            }
            consecutiveStatusFailures = 0;
            if (!isTerminalSettingsOauthStatus(status)) {
                if (consecutiveAttendedPolls < MAX_CONSECUTIVE_ATTENDED_POLLS) {
                    return 'continue';
                }
                if (!pageLostFocus) {
                    rejectCompletion(new APIError(0, options.startFailureMessage, { code: 'oauth_popup_blocked' }), 'blocked');
                    return 'stop';
                }
            }
            resolveCompletion({ ok: status === 'ready', oauthStatus: status }, 'completed');
            return 'stop';
        }
    });

    return await completion.promise;
};

export { openOauthPopupAndWait };
export type { OAuthPopupResult, OAuthPopupFlowOptions };
