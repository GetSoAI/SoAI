/* SoAI - Software update outcome and server version recovery [frontend/assets/ts/app/bootstrap/stages/applifecycle/softwareUpdateRecovery.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createGlobalPresentationOwner } from '@core/presentationOwner.ts';
import { APPLICATION_UPDATE_HISTORY_KEY, saveCompletedUpdate, type UpdateHistoryStorage } from '@core/updates/updateHistory.ts';
import { readBackendUpdateOutcome } from '@app/bootstrap/stages/applifecycle/backendUpdateOutcome.ts';
import type { Router } from '@core/routing/router/Router.ts';
import type { RestartOverlayApi } from '@app/bootstrap/stages/applifecycle/types.ts';
import type { SoftwareUpdateDiagnostics, SoftwareUpdateDiagnosticsClassification, SoftwareUpdateNotice } from '@core/api/contracts/softwareContracts.ts';
import type { SystemHealthResponse } from '@core/api/contracts/systemContracts.ts';
import type { SoftwareEndpoints } from '@core/api/endpoints/software.ts';
import { probeFetch } from '@core/api/probeFetch.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import type { AuthManager } from '@core/auth/public.ts';
import { SequenceToken } from '@core/concurrency/sequenceToken.ts';
import { resolve } from '@core/dom/dom.ts';
import { createHtmlFragment } from '@core/dom/html.ts';
import { getDocument, getLocation } from '@core/environment/public.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';

const SERVER_VERSION_PROBE_TIMEOUT_MS = 15000;
const FRONTEND_ENTRY_SELECTOR = 'script[type="module"][data-soai-entry][src]';

interface SoftwareUpdateRecoveryDependencies {
    readonly frontendVersion: string;
    storage: UpdateHistoryStorage;
    router: Pick<Router, 'navigate' | 'getCurrentRoute'>;
    auth: Pick<AuthManager, 'onLogout'>;
    api: {
        software: Pick<SoftwareEndpoints, 'getUpdateNotice' | 'acknowledgeUpdateNotice' | 'getUpdateDiagnostics'>;
        system: { health: (options?: RequestOptions) => Promise<SystemHealthResponse> };
    };
    restartOverlay: Pick<RestartOverlayApi, 'currentType'>;
}

interface ServerVersionMonitor {
    verify: (signal?: AbortSignal) => Promise<void>;
}

const outcomeSequences = new WeakMap<WeakKey, SequenceToken>();

const readOutcomeSequence = (owner: WeakKey): SequenceToken => {
    const existing = outcomeSequences.get(owner);
    if (existing !== undefined) return existing;
    const created = new SequenceToken();
    outcomeSequences.set(owner, created);
    return created;
};

const describeDiagnosticsClassification = (classification: SoftwareUpdateDiagnosticsClassification): string => {
    switch (classification) {
        case 'retained_copy_mismatch':
            return i18n.t('updates.outcome.diagnosticsRetainedCopyMismatch');
        case 'installed_original_changed':
            return i18n.t('updates.outcome.diagnosticsInstalledOriginalChanged');
        case 'source_unverifiable':
            return i18n.t('updates.outcome.diagnosticsSourceUnverifiable');
        case 'snapshot_operation_failed':
            return i18n.t('updates.outcome.diagnosticsSnapshotOperationFailed');
        case 'interrupted_preparation':
            return i18n.t('updates.outcome.diagnosticsInterruptedPreparation');
    }
};

const readFailureDiagnostics = async ({ api }: Pick<SoftwareUpdateRecoveryDependencies, 'api'>, taskId: string, signal: AbortSignal): Promise<SoftwareUpdateDiagnostics | null> => {
    try {
        return await api.software.getUpdateDiagnostics(taskId, { signal });
    } catch (error) {
        if (isAbortError(error)) return null;
        errorHandler.debug('AppLifecycle', 'Software update diagnostics are not available to this session', ensureError(error));
        return null;
    }
};

const describeFailure = (notice: SoftwareUpdateNotice, diagnostics: SoftwareUpdateDiagnostics | null): string => {
    const failure = i18n.t('updates.outcome.failureMessage', { version: notice.toVersion, previousVersion: notice.fromVersion });
    if (diagnostics === null || diagnostics.status !== 'available' || diagnostics.location === null || diagnostics.classification === null || diagnostics.reference === null) return failure;
    const details = i18n.t('updates.outcome.diagnosticsMessage', { summary: describeDiagnosticsClassification(diagnostics.classification), location: diagnostics.location, reference: diagnostics.reference });
    return `${failure}\n\n${details}`;
};

const presentSoftwareUpdateOutcome = async ({ api, auth, router, storage }: Pick<SoftwareUpdateRecoveryDependencies, 'api' | 'auth' | 'router' | 'storage'>): Promise<void> => {
    const presentationOwner = createGlobalPresentationOwner('update-outcome');
    const sequence = readOutcomeSequence(api.software);
    const presentation = sequence.next();
    const controller = new AbortController();
    const unsubscribe = auth.onLogout(() => controller.abort());
    try {
        const notice = await api.software.getUpdateNotice({ signal: controller.signal });
        if (notice === null || controller.signal.aborted || !sequence.isActive(presentation)) return;
        const completed = notice.status === 'completed';
        let historySaved = true;
        if (completed) {
            try {
                await saveCompletedUpdate(storage, APPLICATION_UPDATE_HISTORY_KEY, notice.finishedAtMs);
            } catch (error) {
                historySaved = false;
                errorHandler.warn('AppLifecycle', 'Completed software update history could not be saved', ensureError(error));
            }
        }
        const diagnostics = completed ? null : await readFailureDiagnostics({ api }, notice.taskId, controller.signal);
        if (controller.signal.aborted || !sequence.isActive(presentation)) return;
        const backendOutcome: Awaited<ReturnType<typeof readBackendUpdateOutcome>> = completed ? await readBackendUpdateOutcome(router, controller.signal) : {};
        if (controller.signal.aborted || !sequence.isActive(presentation)) return;
        const { waitForReview, ...noticeOptions } = backendOutcome;
        const acknowledged = await requireDialogsService().showNotice({
            owner: presentationOwner,
            ...noticeOptions,
            signal: controller.signal,
            title: completed ? i18n.t('updates.outcome.successTitle') : i18n.t('updates.outcome.failureTitle'),
            message: completed ? `${i18n.t('updates.outcome.successMessage', { version: notice.toVersion })}${historySaved ? '' : `\n\n${i18n.t('updates.history.unavailable')}`}` : describeFailure(notice, diagnostics),
            variant: completed ? 'success' : 'danger'
        });
        const reviewed = !acknowledged && waitForReview ? await waitForReview() : false;
        if ((!acknowledged && !reviewed) || controller.signal.aborted || !sequence.isActive(presentation)) return;
        if (!historySaved) return;
        await api.software.acknowledgeUpdateNotice(notice.taskId, { signal: controller.signal });
    } catch (error) {
        if (isAbortError(error)) return;
        throw ensureError(error);
    } finally {
        unsubscribe();
    }
};

const hasReplacementFrontend = async (signal?: AbortSignal): Promise<boolean> => {
    const document = getDocument();
    const currentEntry = resolve(FRONTEND_ENTRY_SELECTOR, document);
    if (!(currentEntry instanceof HTMLScriptElement)) throw new Error('The active WebUI entry is missing');
    const pageUrl = new URL(getLocation().href);
    pageUrl.hash = '';
    const deadline = new AbortController();
    const timer = new TimeoutTimer(SERVER_VERSION_PROBE_TIMEOUT_MS, () => deadline.abort());
    timer.start();
    try {
        return await runWithAbortSignalScope([signal, deadline.signal], async (probeSignal) => {
            const response = await probeFetch(pageUrl.href, { credentials: 'same-origin', signal: probeSignal });
            if (!response.ok || response.redirected || !response.headers.get('content-type')?.startsWith('text/html')) throw new Error('The WebUI reload target did not return HTML');
            const markup = createHtmlFragment({ documentRef: document, html: await response.text() });
            const replacementEntry = resolve(FRONTEND_ENTRY_SELECTOR, markup);
            const replacementSource = replacementEntry?.getAttribute('src');
            if (!replacementSource || replacementEntry?.getAttribute('data-soai-entry') !== currentEntry.getAttribute('data-soai-entry')) throw new Error('The WebUI reload target did not return the expected entry');
            const replacementUrl = new URL(replacementSource, pageUrl);
            if (replacementUrl.origin !== pageUrl.origin) throw new Error('The WebUI reload target returned an entry from another origin');
            return replacementUrl.pathname !== new URL(currentEntry.src).pathname;
        });
    } catch (error) {
        if (deadline.signal.aborted && !signal?.aborted) throw new Error('The WebUI reload target probe timed out', { cause: error });
        throw ensureError(error);
    } finally {
        timer.stop();
    }
};

const createServerVersionMonitor = ({ api, restartOverlay, frontendVersion }: SoftwareUpdateRecoveryDependencies): ServerVersionMonitor => {
    const presentationOwner = createGlobalPresentationOwner('server-version');
    let reloadPromptOpen = false;
    const probes = new SequenceToken();
    const canOfferReload = (probe: number): boolean => probes.isActive(probe) && !reloadPromptOpen && restartOverlay.currentType !== 'update-soai';
    const verify = async (signal?: AbortSignal): Promise<void> => {
        throwIfAborted(signal);
        const probe = probes.next();
        const { version } = await api.system.health({ timeoutMs: SERVER_VERSION_PROBE_TIMEOUT_MS, signal });
        throwIfAborted(signal);
        if (version === frontendVersion || !canOfferReload(probe)) return;
        const hasReplacement = await hasReplacementFrontend(signal);
        throwIfAborted(signal);
        if (!canOfferReload(probe)) return;
        if (!hasReplacement) {
            errorHandler.warn('AppLifecycle', 'The running backend and WebUI versions differ and the server still serves the active WebUI build', { frontendVersion, version });
            return;
        }
        reloadPromptOpen = true;
        try {
            const reload = await requireDialogsService().showConfirmation({
                owner: presentationOwner,
                signal,
                title: i18n.t('updates.outcome.reloadTitle'),
                message: i18n.t('updates.outcome.reloadMessage', { version }),
                confirmText: i18n.t('common.connection.reloadPage'),
                cancelText: i18n.t('updates.outcome.later'),
                variant: 'info',
                confirmVariant: 'ui-variant-accent'
            });
            if (reload && !signal?.aborted) getLocation().reload();
        } finally {
            reloadPromptOpen = false;
        }
    };
    return { verify };
};

export { createServerVersionMonitor, presentSoftwareUpdateOutcome };
export type { ServerVersionMonitor, SoftwareUpdateRecoveryDependencies };
