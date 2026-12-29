/* SoAI - Shared auth effects [frontend/assets/ts/core/auth/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { clearCsrfToken } from '@core/api/csrf.ts';
import { AUTH_TAG } from '@core/auth/constants.ts';
import { isSessionInvalidApiError } from '@core/auth/sessionFailure.ts';
import type { AuthRecoverySupervisor } from '@core/auth/recoverySupervisor.ts';
import type { AuthManagerServiceResolver, AuthManagerStateHandle } from '@core/auth/internalContracts.ts';
import type { InitializeOptions, SessionInvalidationResult, WebuiUser, WizardStatus } from '@core/auth/types.ts';
import { connectSharedState } from '@core/auth/sharedState.ts';
import { addCallback, applyUserSession, beginTerminalAuthIntent, buildSessionPayload, canApplyAuthenticatedEpoch, clearSession, notifyLogin, notifyLogout, serializeUser } from '@core/auth/state.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isDetailedWizardStatus } from '@core/api/contracts/wizardLicensingContracts.ts';
import { APIError } from '@core/apiError.ts';

interface RotatedSessionRecoveryRequest extends AuthManagerServiceResolver {
    state: AuthManagerStateHandle;
    recovery: AuthRecoverySupervisor;
    signal: AbortSignal;
    expectedEpoch: number;
    reconcile: (user: WebuiUser) => Promise<void>;
}

const recoverRotatedSessionAuthManager = async (request: RotatedSessionRecoveryRequest): Promise<void> => {
    const isCurrent = (): boolean => !request.signal.aborted && canApplyAuthenticatedEpoch(request.state, request.expectedEpoch);
    if (!isCurrent()) return;
    try {
        const api = await request.resolveApi();
        if (!isCurrent()) return;
        const user = await request.recovery.recoverClosure(api, request.signal);
        if (!isCurrent()) return;
        await request.reconcile(user);
        if (!isCurrent()) return;
        const storage = await request.resolveStorage();
        if (!isCurrent()) return;
        const operation = await request.recovery.resume(user, api, storage, request.signal);
        if (operation !== null && isCurrent()) await request.reconcile(operation.user);
    } catch (error) {
        if (!isCurrent()) return;
        const runtimeError = ensureError(error);
        if (runtimeError instanceof APIError && runtimeError.status === 401) {
            beginTerminalAuthIntent(request.state);
            await invalidateSessionAuthManager(request.state, request.resolveStorage);
        }
        throw runtimeError;
    }
};

const initializeAuthManager = async (state: AuthManagerStateHandle, resolveApi: AuthManagerServiceResolver['resolveApi'], resolveStorage: AuthManagerServiceResolver['resolveStorage'], runAuthTransition: <T>(operation: () => Promise<T>) => Promise<T>, epoch: number, options: InitializeOptions = {}): Promise<boolean | undefined> => {
    if (!canApplyAuthenticatedEpoch(state, epoch)) return false;
    await connectSharedState(
        state,
        {
            notifyLogin,
            notifyLogout,
            persistLogin: async (user) => {
                const storage = await resolveStorage();
                const session = buildSessionPayload(user);
                if (session) {
                    storage.setSession(session);
                }
                await storage.setAuthenticated(true, { authTransitionOwned: true });
            },
            persistLogout: async () => {
                const storage = await resolveStorage();
                storage.clearSession();
                await storage.setAuthenticated(false, { authTransitionOwned: true });
            },
            probeAuthenticatedUser: async (announcement) => {
                const api = await resolveApi();
                const user = await api.webui.auth.getMe({ authTransitionOwned: true });
                return user.id === announcement.id ? user : null;
            }
        },
        serializeUser,
        runAuthTransition
    );
    if (!canApplyAuthenticatedEpoch(state, epoch)) return false;
    if (options?.wizardState) {
        state.wizardStatusSnapshot = options.wizardState;
    }
    if (options.skipSessionProbe === true) {
        await clearSession(state, resolveStorage);
        return false;
    }
    try {
        const api = await resolveApi();
        if (!canApplyAuthenticatedEpoch(state, epoch)) return false;
        const user = await api.webui.auth.getMe({ authTransitionOwned: true });
        if (!canApplyAuthenticatedEpoch(state, epoch)) return false;
        const wasSessionStored = await applyUserSession(state, user, resolveStorage, undefined, epoch, 'session-read');
        return wasSessionStored;
    } catch (error) {
        if (!canApplyAuthenticatedEpoch(state, epoch)) return false;
        const err = ensureError(error);
        if (isSessionInvalidApiError(err)) {
            await clearSession(state, resolveStorage);
            return false;
        }
        if (!state.isAuthenticated) throw err;
        errorHandler.warn(AUTH_TAG, 'Initialization failed', err);
    }
    return undefined;
};

const runSessionInvalidation = async (state: AuthManagerStateHandle, resolveStorage: AuthManagerServiceResolver['resolveStorage'], revokeServerSession: (() => Promise<void>) | null): Promise<SessionInvalidationResult> => {
    const activeInvalidation = state.sessionInvalidationPromise;
    if (activeInvalidation !== null) {
        return activeInvalidation;
    }
    state.isLoggingOut = true;
    const invalidation = (async (): Promise<SessionInvalidationResult> => {
        const serverRevocation = revokeServerSession?.().catch((error) => {
            errorHandler.warn(AUTH_TAG, 'Server session revocation failed after local sign-out', ensureError(error));
        });
        clearCsrfToken();
        await clearSession(state, resolveStorage);
        const storage = await resolveStorage();
        storage.clearRedirectAfterLogin();
        await serverRevocation;
        return { status: 'signedOut' };
    })();
    state.sessionInvalidationPromise = invalidation;
    try {
        return await invalidation;
    } finally {
        if (state.sessionInvalidationPromise === invalidation) {
            state.sessionInvalidationPromise = null;
            state.isLoggingOut = false;
        }
    }
};

const invalidateSessionAuthManager = async (state: AuthManagerStateHandle, resolveStorage: AuthManagerServiceResolver['resolveStorage']): Promise<SessionInvalidationResult> => runSessionInvalidation(state, resolveStorage, null);

const logoutAuthManager = async (state: AuthManagerStateHandle, resolveApi: AuthManagerServiceResolver['resolveApi'], resolveStorage: AuthManagerServiceResolver['resolveStorage']): Promise<SessionInvalidationResult> => {
    if (!state.isAuthenticated) {
        return { status: 'signedOut' };
    }
    try {
        return await runSessionInvalidation(state, resolveStorage, async (): Promise<void> => {
            const api = await resolveApi();
            await api.webui.auth.logout();
        });
    } catch (error) {
        const err = ensureError(error);
        errorHandler.error(AUTH_TAG, 'Logout failed', err);
        throw err;
    }
};

const checkWizardStatus = async (state: AuthManagerStateHandle, resolveApi: AuthManagerServiceResolver['resolveApi']): Promise<boolean> => {
    const epoch = state.authEpoch;
    try {
        const api = await resolveApi();
        const lookup = await api.webui.wizard.status();
        if (state.authEpoch === epoch) state.wizardStatusSnapshot = isDetailedWizardStatus(lookup) ? lookup : null;
        return lookup.setupNeeded;
    } catch (error) {
        const err = ensureError(error);
        errorHandler.error(AUTH_TAG, 'Wizard status lookup failed', err);
        throw ensureError(err);
    }
};

const getWizardStatusSnapshot = (state: AuthManagerStateHandle): WizardStatus | null => (state.wizardStatusSnapshot ? { ...state.wizardStatusSnapshot } : null);

const onAuthLogin = (state: AuthManagerStateHandle, callback: (user: WebuiUser | null) => void | Promise<void>): (() => void) => addCallback(state.loginCallbacks, callback);

const onAuthLogout = (state: AuthManagerStateHandle, callback: () => void | Promise<void>): (() => void) => addCallback(state.logoutCallbacks, callback);

export { checkWizardStatus, getWizardStatusSnapshot, initializeAuthManager, invalidateSessionAuthManager, logoutAuthManager, notifyLogin, notifyLogout, onAuthLogin, onAuthLogout, recoverRotatedSessionAuthManager };
