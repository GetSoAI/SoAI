/* SoAI - Authentication request admission independent of public page ownership [frontend/assets/ts/core/auth/authenticationAdmission.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { beginAuthenticatedEpoch } from '@core/auth/epochIntent.ts';
import type { AuthManagerStateHandle } from '@core/auth/internalContracts.ts';
import type { LifecycleRun } from '@core/lifecycle/lifecycleScope.ts';

interface AuthenticationAttempt {
    readonly type: 'entry' | 'replacement';
    readonly authEpoch: number;
    readonly run: LifecycleRun;
}

const beginAuthenticationAttempt = (state: AuthManagerStateHandle): AuthenticationAttempt => {
    const type = state.isAuthenticated ? 'replacement' : 'entry';
    const authEpoch = type === 'replacement' ? beginAuthenticatedEpoch(state) : state.authEpoch;
    return { type, authEpoch, run: state.authenticationAttempts.begin('authentication-attempt-superseded') };
};

const isAuthenticationAttemptCurrent = (state: AuthManagerStateHandle, attempt: AuthenticationAttempt): boolean => state.authEpoch === attempt.authEpoch && state.authenticationAttempts.isCurrent(attempt.run);

export { beginAuthenticationAttempt, isAuthenticationAttemptCurrent };
export type { AuthenticationAttempt };
