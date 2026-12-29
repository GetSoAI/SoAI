/* SoAI - Frontend application fresh install recovery [frontend/assets/ts/app/bootstrap/stages/applifecycle/freshInstallRecovery.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AuthManager } from '@core/auth/public.ts';
import { isFreshInstallWizardStatus } from '@core/auth/wizardStatus.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';

type FreshInstallRecovery = () => Promise<boolean>;
type RecoveryAuth = Pick<AuthManager, 'authEpoch' | 'isAuthenticated' | 'checkWizardStatus' | 'getWizardStatusSnapshot' | 'invalidateSession'>;

interface FreshInstallRecoveryState {
    readonly epoch: number;
    task: Promise<boolean> | null;
}

const recoveryStates: WeakMap<RecoveryAuth, FreshInstallRecoveryState> = new WeakMap();

const runFreshInstallRecovery = async (auth: RecoveryAuth, epoch: number): Promise<boolean> => {
    try {
        await auth.checkWizardStatus();
    } catch (error) {
        if (auth.authEpoch === epoch && !isAbortError(error)) errorHandler.warn('AppLifecycle', 'Fresh install wizard status probe failed', ensureError(error));
        return false;
    }
    if (auth.authEpoch !== epoch || !auth.isAuthenticated || !isFreshInstallWizardStatus(auth.getWizardStatusSnapshot())) return false;
    await auth.invalidateSession();
    return true;
};

const getFreshInstallRecovery = ({ auth }: { auth: RecoveryAuth }): FreshInstallRecovery => {
    const epoch = auth.authEpoch;
    const existing = recoveryStates.get(auth);
    const state = existing?.epoch === epoch ? existing : { epoch, task: null };
    recoveryStates.set(auth, state);
    return async (): Promise<boolean> => {
        if (auth.authEpoch !== epoch || !auth.isAuthenticated) return false;
        state.task ??= runFreshInstallRecovery(auth, epoch).finally(() => {
            state.task = null;
        });
        return state.task;
    };
};

export { getFreshInstallRecovery };
