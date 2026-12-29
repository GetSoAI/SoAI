/* SoAI - Studio model, translation and access context loading [frontend/assets/ts/pages/studio/controllers/CatalogController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { STUDIO_OPERATIONS, type StudioContext } from '@core/api/contracts/studioContextContracts.ts';
import type { TranslationContext } from '@core/api/contracts/translationContracts.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { NO_STUDIO_ACCESS, studioAccess, type StudioAccess } from '@core/studio/access.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { projectStudioCatalog } from '@pages/studio/mappers/catalogDomain.ts';
import type { StudioTranslationChoices } from '@pages/studio/rendering/composerPromptFieldWidget.ts';
import { isTransientStudioFailure, STUDIO_RECOVERY_ATTEMPTS, studioRetryDelayMs } from '@pages/studio/services/recoveryPolicyDomain.ts';
import { reconcileModel, reconcileSize, reconcileUpscale } from '@pages/studio/state/reconcileState.ts';

const MODEL_HASH_SUFFIX = /-[0-9a-f]{16}$/u;
const EXTERNAL_PREFIX = /^external-/u;
const CONTEXT_RECOVERY_ATTEMPTS = 9;

const needsBackendRecheck = (context: StudioContext): boolean => !context.models.some((model) => !model.builtIn) && context.unavailableModels.some((model) => STUDIO_OPERATIONS.some((operation) => model.operations[operation]?.some((exclusion) => exclusion.reason === 'image_backend_unavailable')));

const translationLabel = (id: string): string => id.replace(MODEL_HASH_SUFFIX, '').replace(EXTERNAL_PREFIX, '');

type StudioLoadOutcome<T> = { readonly type: 'loaded'; readonly value: T } | { readonly type: 'superseded' } | { readonly type: 'failed'; readonly error: Error };

class CatalogController {
    readonly #host: StudioPageHost;
    #translation: StudioTranslationChoices = { models: [] };
    #runtimeId: string | null = null;
    #translationRuntimeId: string | null = null;
    readonly #accessRequest = new LatestRequestController();
    readonly #catalogRequest = new LatestRequestController();
    readonly #translationRequest = new LatestRequestController();

    constructor(host: StudioPageHost) {
        this.#host = host;
    }

    get translation(): StudioTranslationChoices {
        return this.#translation;
    }

    get runtimeId(): string | null {
        return this.#runtimeId;
    }

    get translationRuntimeId(): string | null {
        return this.#translationRuntimeId;
    }

    async load(signal: AbortSignal, render: () => void): Promise<boolean> {
        const { state, api } = this.#host;
        if (state.catalogStatus !== 'ready') state.catalogStatus = 'loading';
        return (
            (await this.#catalogRequest.runLatest((run) =>
                runWithAbortSignalScope([run.signal, signal], async (active) => {
                    const outcome = await this.#recover(
                        (attemptSignal) => api.studio.context({ signal: attemptSignal }),
                        active,
                        (context) => {
                            if (!needsBackendRecheck(context)) return false;
                            if (state.catalogStatus === 'loading') {
                                this.#applyContext(context);
                                render();
                            }
                            return true;
                        }
                    );
                    if (outcome.type === 'superseded' || active.aborted || !this.#host.isCurrent()) return false;
                    if (outcome.type === 'failed') {
                        this.#runtimeId = null;
                        state.catalogStatus = 'error';
                        this.#host.feedback.handle(outcome.error, 'StudioCatalogLoad', { severity: 'warn' });
                    } else this.#applyContext(outcome.value);
                    render();
                    return true;
                })
            )) ?? false
        );
    }

    async loadTranslation(signal: AbortSignal): Promise<boolean> {
        const { state } = this.#host;
        state.translationStatus = 'loading';
        return (
            (await this.#translationRequest.runLatest((run) =>
                runWithAbortSignalScope([run.signal, signal], async (active) => {
                    const outcome = await this.#recover((attemptSignal) => this.#host.api.translation.context({ signal: attemptSignal }), active);
                    if (outcome.type === 'superseded' || active.aborted || !this.#host.isCurrent()) return false;
                    if (outcome.type === 'failed') {
                        state.translationStatus = 'error';
                        this.#translationRuntimeId = null;
                        this.#host.feedback.handle(outcome.error, 'StudioTranslationCatalog', { severity: 'warn' });
                    } else {
                        state.translationStatus = 'ready';
                        this.#applyTranslation(outcome.value);
                    }
                    return true;
                })
            )) ?? false
        );
    }

    #applyContext(context: StudioContext): void {
        const { state } = this.#host;
        state.catalog = projectStudioCatalog(context);
        this.#runtimeId = context.runtimeId;
        state.catalogStatus = 'ready';
        reconcileModel(state);
        reconcileSize(state);
        reconcileUpscale(state);
    }

    #applyTranslation(context: TranslationContext): void {
        const draft = this.#host.state.draft;
        this.#translationRuntimeId = context.runtimeId;
        this.#translation = { models: context.eligibleModels.map((id) => ({ id, label: translationLabel(id) })) };
        if (draft.translateModel === null || !this.#translation.models.some((model) => model.id === draft.translateModel)) draft.translateModel = this.#translation.models[0]?.id ?? null;
        if (this.#translation.models.length === 0) draft.translate = false;
    }

    refreshAccess(onChange: () => void): void {
        this.#host.run('StudioPermissions', async (signal) => {
            if (await this.#loadAccess(signal)) onChange();
        });
    }

    async #loadAccess(signal: AbortSignal): Promise<boolean> {
        return (
            (await this.#accessRequest.runLatest((run) =>
                runWithAbortSignalScope([run.signal, signal], async (active) => {
                    const access = await this.#access(active);
                    if (access.type === 'superseded' || active.aborted || !this.#host.isCurrent()) return false;
                    if (access.type === 'failed') {
                        this.#host.state.access = NO_STUDIO_ACCESS;
                        this.#host.feedback.handle(access.error, 'StudioPermissions', { severity: 'warn' });
                    } else this.#host.state.access = access.value;
                    return true;
                })
            )) ?? false
        );
    }

    async #access(signal: AbortSignal): Promise<StudioLoadOutcome<StudioAccess>> {
        try {
            const snapshot = await loadWebuiPermissionsSnapshot({ signal });
            return { type: 'loaded', value: studioAccess(snapshot.grantedActions) };
        } catch (error) {
            const runtimeError = ensureError(error);
            if (isAbortError(runtimeError) || signal.aborted) return { type: 'superseded' };
            return { type: 'failed', error: runtimeError };
        }
    }

    async #recover<T>(read: (signal: AbortSignal) => Promise<T>, signal: AbortSignal, recheck?: (value: T) => boolean): Promise<StudioLoadOutcome<T>> {
        for (let attempt = 0; ; attempt += 1) {
            let result: { value: T } | { error: Error };
            try {
                result = { value: await read(signal) };
            } catch (error) {
                result = { error: ensureError(error) };
            }
            if (signal.aborted || !this.#host.isCurrent()) return { type: 'superseded' };
            if ('error' in result) {
                if (isAbortError(result.error)) return { type: 'superseded' };
                if (attempt + 1 >= CONTEXT_RECOVERY_ATTEMPTS || !isTransientStudioFailure(result.error)) return { type: 'failed', error: result.error };
            } else if (attempt + 1 >= STUDIO_RECOVERY_ATTEMPTS || !recheck?.(result.value)) return { type: 'loaded', value: result.value };
            await waitForTimerDelay(this.#host.documentRef.defaultView, studioRetryDelayMs('error' in result ? result.error : null, attempt), signal);
            if (signal.aborted || !this.#host.isCurrent()) return { type: 'superseded' };
        }
    }
}

export { CatalogController };
