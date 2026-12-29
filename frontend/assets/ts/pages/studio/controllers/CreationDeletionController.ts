/* SoAI - Studio job deletion requests and reconciliation [frontend/assets/ts/pages/studio/controllers/CreationDeletionController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_BATCH_LIMIT, type StudioDeletionReceipt } from '@core/api/contracts/studioDeletionContracts.ts';
import { APIError } from '@core/apiError.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { createMutationRequestId, recoverMutationIdentityTimeSkew } from '@core/mutations/mutationIdentity.ts';
import { OperationGate } from '@core/save/public.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { runWithLoadingButton } from '@core/ui/loadingbuttons/service.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { removedResultImages } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { batchDeletable, batchDeletionTargets } from '@pages/studio/mappers/batchDomain.ts';
import type { StudioMutationReceipts } from '@pages/studio/state/mutationReceiptsState.ts';
import { errorCopy, studioFailureFromApiError } from '@pages/studio/mappers/jobStatusDomain.ts';
import { isStudioMutationUncertain, isTransientStudioFailure, STUDIO_RECOVERY_ATTEMPTS, studioRetryDelayMs } from '@pages/studio/services/recoveryPolicyDomain.ts';

interface CreationDeletionHooks {
    readonly receipts: StudioMutationReceipts;
    readonly jobs: JobsController;
}

interface TrackedDeletion {
    readonly members: ReadonlySet<string>;
    readonly focusOrigin: Element | null;
}

const CONFIRMATION_ROUNDS = 3;
const SUBMIT_ATTEMPTS = 2;

const targetIds = (jobs: readonly StudioJob[]): string[] => batchDeletionTargets(jobs).flatMap((job) => (job.taskId === null ? [] : [job.taskId]));

const membershipKey = (taskIds: readonly string[]): string => [...taskIds].sort((left, right) => (left < right ? -1 : left > right ? 1 : 0)).join('\n');

class CreationDeletionController {
    readonly #host: StudioPageHost;
    readonly #hooks: CreationDeletionHooks;
    readonly #gate = new OperationGate<'delete'>('StudioDeletion');
    readonly #retained = new Map<string, string>();
    readonly #tracked = new Map<string, TrackedDeletion>();
    readonly #reported = new Set<string>();
    readonly #reconciling = new Map<string, { again: boolean }>();

    constructor(host: StudioPageHost, hooks: CreationDeletionHooks) {
        this.#host = host;
        this.#hooks = hooks;
        for (const { requestId, taskIds } of hooks.receipts.list('deletion')) {
            this.#retained.set(membershipKey(taskIds), requestId);
            this.#tracked.set(requestId, { members: new Set(taskIds), focusOrigin: null });
        }
    }

    request(membership: () => readonly StudioJob[], control: HTMLElement | null): void {
        if (!this.#host.canMutate()) return;
        if (!this.#host.state.access.submit) {
            this.#host.feedback.warning(i18n.t('studio.blocking.notAllowed'));
            return;
        }
        const release = this.#gate.acquire('delete');
        if (release === null) return;
        const focusOrigin = this.#host.documentRef.activeElement;
        this.#host.run('StudioDelete', async () => {
            try {
                const taskIds = await this.#confirm(membership);
                if (taskIds !== null) await runWithLoadingButton(control, () => this.#submit(taskIds, focusOrigin));
            } finally {
                release();
            }
        });
    }

    async #confirm(membership: () => readonly StudioJob[]): Promise<string[] | null> {
        let changed = false;
        let taskIds = targetIds(membership());
        for (let round = 0; round < CONFIRMATION_ROUNDS; round += 1) {
            const members = membership();
            if (!batchDeletable(members) || taskIds.length === 0 || taskIds.length > STUDIO_BATCH_LIMIT) return null;
            const removedImages = members.some((job) => removedResultImages(this.#host.state, job.key).size > 0);
            const message = [i18n.t('studio.delete.savedImages'), removedImages ? i18n.t('studio.delete.includesRemovedImages') : ''].filter(Boolean).join(' ');
            const confirmed = await this.#host.confirm({
                title: i18n.plural('studio.delete.title', taskIds.length, { count: i18n.formatNumber(taskIds.length) }),
                message: changed ? `${i18n.t('studio.delete.changed')} ${message}` : message,
                confirmText: i18n.t('common.delete'),
                cancelText: i18n.t('common.cancel'),
                irreversible: true,
                variant: 'delete'
            });
            if (!confirmed || !this.#host.canMutate() || !this.#host.state.access.submit) return null;
            const current = membership();
            const next = targetIds(current);
            if (batchDeletable(current) && membershipKey(next) === membershipKey(taskIds)) return taskIds;
            taskIds = next;
            changed = true;
        }
        return null;
    }

    async #submit(taskIds: readonly string[], focusOrigin: Element | null): Promise<void> {
        const key = membershipKey(taskIds);
        const retained = this.#retained.get(key);
        if (retained !== undefined) {
            try {
                const receipt = await this.#host.api.studio.deletion(retained, { signal: this.#host.signal() });
                const tracked = this.#tracked.get(retained);
                if (!this.#host.isCurrent() || tracked === undefined) return;
                this.#tracked.set(retained, { ...tracked, focusOrigin });
                this.#apply(receipt);
                return;
            } catch (error) {
                const failure = ensureError(error);
                if (!(failure instanceof APIError) || failure.status !== 404) {
                    if (this.#host.isCurrent() && !isAbortError(failure)) {
                        this.#host.feedback.handle(failure, 'StudioDeletionStatus', { severity: 'warn' });
                        this.#host.feedback.warning(i18n.t('studio.delete.unconfirmed'));
                    }
                    return;
                }
            }
        }
        for (let attempt = 0; attempt < SUBMIT_ATTEMPTS; attempt += 1) {
            if (!this.#host.canMutate() || !this.#host.state.access.submit) return;
            const requestId = this.#retained.get(key) ?? createMutationRequestId();
            this.#retained.set(key, requestId);
            if (!this.#hooks.receipts.add({ type: 'deletion', requestId, taskIds })) this.#host.feedback.warning(i18n.t('studio.results.storageUnavailable'));
            try {
                const receipt = await this.#host.api.studio.deleteCreations(taskIds, requestId, { signal: this.#host.signal() });
                if (!this.#host.isCurrent()) return;
                this.#retained.delete(key);
                this.#tracked.set(requestId, { members: new Set(taskIds), focusOrigin });
                if (this.#apply(receipt)) this.#reconcileRequest(requestId);
                return;
            } catch (error) {
                const runtimeError = ensureError(error);
                if (isAbortError(runtimeError) || !this.#host.isCurrent()) throw runtimeError;
                if (isStudioMutationUncertain(runtimeError)) {
                    this.#tracked.set(requestId, { members: new Set(taskIds), focusOrigin });
                    this.#reconcileRequest(requestId);
                    return;
                }
                this.#retained.delete(key);
                this.#tracked.delete(requestId);
                this.#hooks.receipts.forget(requestId);
                if (recoverMutationIdentityTimeSkew(runtimeError) && retained === undefined && attempt + 1 < SUBMIT_ATTEMPTS) continue;
                this.#report(runtimeError, taskIds);
                return;
            }
        }
    }

    #report(error: Error, taskIds: readonly string[]): void {
        if (!(error instanceof APIError)) throw error;
        const copy = errorCopy(studioFailureFromApiError(error));
        this.#host.feedback.error(`${copy.title}. ${copy.action}`);
        for (const taskId of taskIds) this.#hooks.jobs.refresh(taskId);
    }

    #apply(receipt: StudioDeletionReceipt): boolean {
        const tracked = this.#tracked.get(receipt.requestId);
        if (tracked === undefined || receipt.targets.length !== tracked.members.size || receipt.targets.some((target) => !tracked.members.has(target.taskId))) throw new TypeError('Studio deletion receipt membership does not match the request');
        let deleted = 0;
        let active = false;
        for (const { taskId, ...deletion } of receipt.targets) {
            const job = this.#hooks.jobs.byTask(taskId);
            if (deletion.phase === 'deleted') {
                if (job !== null) deleted += 1;
                this.#hooks.jobs.removeTask(taskId, tracked.focusOrigin);
                continue;
            }
            active ||= deletion.phase !== 'failed';
            if (job?.task) this.#hooks.jobs.apply(job, { ...job.task, deletion: { requestId: receipt.requestId, ...deletion } });
            const report = `${receipt.requestId}:${taskId}`;
            if (deletion.error !== null && !this.#reported.has(report)) {
                this.#reported.add(report);
                const copy = errorCopy(deletion.error);
                this.#host.feedback.error(`${copy.title}. ${copy.action}`);
            }
        }
        if (!active) {
            const key = membershipKey([...tracked.members]);
            if (this.#retained.get(key) === receipt.requestId) this.#retained.delete(key);
            this.#tracked.delete(receipt.requestId);
            this.#hooks.receipts.forget(receipt.requestId);
        }
        if (deleted > 0) this.#host.announce(i18n.plural('studio.announce.deleted', deleted, { count: i18n.formatNumber(deleted) }));
        return active;
    }

    #reconcileRequest(requestId: string): void {
        const running = this.#reconciling.get(requestId);
        if (running !== undefined) {
            running.again = true;
            return;
        }
        const entry = { again: false };
        this.#reconciling.set(requestId, entry);
        this.#host.run('StudioDeletionStatus', async (signal) => {
            try {
                let attempt = 0;
                while (this.#host.isCurrent() && !signal.aborted && this.#tracked.has(requestId)) {
                    entry.again = false;
                    let receipt: StudioDeletionReceipt;
                    try {
                        receipt = await this.#host.api.studio.deletion(requestId, { signal });
                    } catch (error) {
                        const failure = ensureError(error);
                        if (!this.#host.isCurrent() || signal.aborted || isAbortError(failure)) return;
                        if (failure instanceof APIError && failure.status === 404) {
                            this.#host.feedback.warning(i18n.t('studio.delete.unconfirmed'));
                            return;
                        }
                        if (attempt + 1 >= STUDIO_RECOVERY_ATTEMPTS || !isTransientStudioFailure(failure)) throw failure;
                        await waitForTimerDelay(this.#host.documentRef.defaultView, studioRetryDelayMs(failure, attempt), signal);
                        attempt += 1;
                        continue;
                    }
                    if (!this.#host.isCurrent() || signal.aborted || !this.#tracked.has(requestId)) return;
                    if (!this.#apply(receipt) || !entry.again) return;
                    attempt = 0;
                }
            } finally {
                this.#reconciling.delete(requestId);
            }
        });
    }

    invalidated(taskIds: readonly string[]): void {
        const pending = new Set(taskIds);
        for (const [requestId, { members }] of this.#tracked) {
            if (!taskIds.some((taskId) => members.has(taskId))) continue;
            for (const taskId of members) pending.delete(taskId);
            this.#reconcileRequest(requestId);
        }
        for (const taskId of pending) if (this.#hooks.jobs.byTask(taskId) !== null) this.#hooks.jobs.refresh(taskId);
    }

    revealed(): void {
        for (const requestId of this.#tracked.keys()) this.#reconcileRequest(requestId);
    }
}

export { CreationDeletionController };
