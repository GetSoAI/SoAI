/* SoAI - Preset library lifecycle and collection ownership [frontend/assets/ts/core/presets/library/PresetLibraryController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { bindWindowReactivation } from '@core/dom/windowReactivation.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { FieldStateTracker } from '@core/forms/fieldStateTracker.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetRecord, PresetSections } from '@core/presets/contracts.ts';
import { executePresetApply } from '@core/presets/library/apply.ts';
import { createPresetEditorDraft, createPresetRecordEditorDraft, reconcilePresetEditorDraft, type PresetEditorDraft, type PresetLibraryDefinition, type PresetLibraryHost, type PresetLibraryViewState } from '@core/presets/library/contracts.ts';
import { PRESET_EDITOR_NAME_SELECTOR } from '@core/presets/library/focus.ts';
import { clonePresetRecord, clonePresetSections, executePresetMutation, executePresetReset, reconcileCommittedPresetRecord, reportPresetActionFailure, translatePresetMutationFailure, type PresetMutationRequest, type PresetMutationResult } from '@core/presets/library/mutations.ts';
import { applyPresetLibraryOperationState, disconnectPresetLibraryPresentation, initializePresetLibraryPresentation, readPresetId, renderPresetLibrary, syncPresetEditorNamePresentation } from '@core/presets/library/presentation.ts';
import { createLayoutFrameManager } from '@core/primitives/layoutFrameManager.ts';
import { getStreamResources, getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import type { ResourceReconciliationSnapshot } from '@core/realtime/streammanager/resources/resourceReconciliationTypes.ts';
import { hasSameResourceAuthority } from '@core/realtime/streammanager/resources/resourceSnapshotProjection.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { createDedupingOperationFailureReporter } from '@core/ui/notifications/operationFailure.ts';

class PresetLibraryController<SectionId extends string> {
    readonly #definition: PresetLibraryDefinition<SectionId>;
    readonly #host: PresetLibraryHost<SectionId>;
    readonly #sectionIds: readonly SectionId[];
    #unsubscribeLibrary: (() => void) | null = null;
    #failureNotified = false;
    readonly #operationDisposer: () => void;
    readonly #nameTracker: FieldStateTracker;
    readonly #renderFrame = createLayoutFrameManager();
    #session = 0;
    #unsubscribe: (() => void) | null = null;
    #reactivationDisposer: (() => void) | null = null;
    #state: PresetLibraryViewState<SectionId> = { phase: 'idle', records: [], searchQuery: '', stale: false, lastSuccessAtMs: null, structurallyInvalidCount: 0, editor: null, sectionChoices: [], operationPending: false };

    constructor(definition: PresetLibraryDefinition<SectionId>, host: PresetLibraryHost<SectionId>) {
        this.#definition = definition;
        this.#host = host;
        this.#sectionIds = definition.sections.map((section) => section.id);
        initializePresetLibraryPresentation(definition, host.root);
        this.#nameTracker = new FieldStateTracker({ getElement: () => dom.resolve(PRESET_EDITOR_NAME_SELECTOR, host.root) });
        this.#operationDisposer = host.subscribeOperation(() => {
            this.#state = { ...this.#state, operationPending: host.isOperationPending() };
            if (this.#unsubscribe) applyPresetLibraryOperationState(this.#host.root, this.#state.operationPending);
        });
    }

    open(readSignal: AbortSignal): void {
        this.close();
        this.#session += 1;
        const session = this.#session;
        readSignal.addEventListener(
            'abort',
            () => {
                if (session === this.#session) this.close();
            },
            { once: true }
        );
        this.#state = { ...this.#state, phase: 'idle', stale: false, editor: null, sectionChoices: this.#host.configuration.sectionChoices(), operationPending: this.#host.isOperationPending() };
        this.#unsubscribe = this.#definition.scope.invalidation.subscribe(() => this.#handleInvalidation(), true);
        this.#reactivationDisposer = bindWindowReactivation(() => this.refresh());
        this.#unsubscribeLibrary = getStreamSubscriptions().subscribeResourceState(
            this.#definition.scope.resource,
            (snapshot) => {
                if (session === this.#session) this.#receiveLibrary(snapshot);
            },
            { ensureStart: false }
        );
        this.refresh();
    }

    close(): void {
        this.#renderFrame.cancel();
        this.#failureNotified = false;
        this.#session += 1;
        this.#unsubscribeLibrary?.();
        this.#unsubscribeLibrary = null;
        this.#unsubscribe?.();
        this.#reactivationDisposer?.();
        this.#reactivationDisposer = null;
        disconnectPresetLibraryPresentation(this.#definition, this.#host.root);
        this.#unsubscribe = null;
        this.#state = { ...this.#state, editor: null, operationPending: this.#host.isOperationPending() };
    }

    dispose(): void {
        this.close();
        this.#operationDisposer();
    }

    refreshLocalization(): void {
        this.#setState(this.#state);
    }

    refresh(): void {
        if (this.#unsubscribeLibrary) getStreamResources().invalidate(this.#definition.scope.resource, 'preset-library-invalidated');
    }

    #receiveLibrary(snapshot: ResourceReconciliationSnapshot): void {
        const { scope } = this.#definition;
        if (snapshot.status === 'ready') {
            const library = scope.readLibrary();
            if (library === null || library !== snapshot.value) return;
            const records = library.presets.map((record) => clonePresetRecord(record, this.#sectionIds));
            this.#failureNotified = false;
            this.#setState({ ...this.#state, phase: 'ready', records, stale: false, lastSuccessAtMs: scope.readUpdatedAt(), structurallyInvalidCount: library.structurallyInvalidCount, editor: reconcilePresetEditorDraft(this.#state.editor, records) });
            return;
        }
        const loading = snapshot.status === 'initializing' || snapshot.status === 'recovering';
        this.#setState({ ...this.#state, phase: loading ? 'loading' : 'error', stale: this.#state.lastSuccessAtMs !== null });
        if (snapshot.status === 'error' && snapshot.error && !this.#failureNotified) {
            this.#failureNotified = true;
            createDedupingOperationFailureReporter({ host: { showNotification: (message, type) => this.#host.show(message, type), handleError: (error) => errorHandler.warn(this.#definition.diagnosticsModule, 'Preset refresh failed', error) } }).report(snapshot.error, { errorMessage: i18n.t('presets.library.loadFailed'), rawMessage: true, context: 'Preset library' });
        }
    }

    updateSearch(value: string): void {
        this.#setState({ ...this.#state, searchQuery: value });
    }

    enterTab(): void {
        if (!this.#unsubscribe) return;
        this.#setState({ ...this.#state, sectionChoices: this.#host.configuration.sectionChoices() });
    }

    resetLibrary(): void {
        const release = this.#host.acquireOperation();
        if (!release) return;
        const session = this.#session;
        const { scope, diagnosticsModule } = this.#definition;
        void requireDialogsService()
            .showConfirmation({ owner: this.#host.owner, title: i18n.t('presets.library.resetTitle'), message: this.#definition.messages.resetMessage(), irreversible: true, confirmText: i18n.t('presets.library.resetAction'), variant: 'delete', confirmVariant: 'ui-variant-warning' })
            .then(async (confirmed) => {
                if (!confirmed || session !== this.#session) return;
                const authority = getStreamResources().getReconciliationSnapshot(scope.resource);
                const result = await this.#host.runTask(`${this.#definition.operationPrefix}:reset`, () => executePresetReset(this.#definition, this.#host.api));
                if (!result) return;
                if (result.status === 'failed') {
                    if (session === this.#session) this.#host.show(i18n.t('presets.library.resetFailed'), 'error');
                    return;
                }
                const project = session === this.#session && hasSameResourceAuthority(authority, getStreamResources().getReconciliationSnapshot(scope.resource));
                if (session === this.#session) this.refresh();
                scope.invalidation.publish(false);
                if (project) this.#setState({ ...this.#state, phase: 'ready', records: [], stale: true, structurallyInvalidCount: 0, editor: null });
                if (session === this.#session) this.#host.show(i18n.t('presets.library.resetSuccess', { count: result.deleted }), 'success');
            })
            .catch((error) => reportPresetActionFailure(diagnosticsModule, error, 'Preset library reset failed', 'reset', (message) => this.#host.show(message, 'error')))
            .finally(release);
    }

    updateEditorName(value: string): void {
        const editor = this.#state.editor;
        if (!editor) return;
        this.#state = { ...this.#state, editor: { ...editor, name: value, nameConflict: false } };
        if (!this.#unsubscribe) return;
        syncPresetEditorNamePresentation(this.#definition, this.#host.root, this.#state);
        this.#syncNameFieldState();
    }

    updateEditorSection(value: string, selected: boolean): void {
        const editor = this.#state.editor;
        const sectionId = this.#sectionIds.find((id) => id === value);
        if (!editor || editor.mode === 'rename' || sectionId === undefined) return;
        const sections = new Set(editor.selectedSections);
        if (selected) sections.add(sectionId);
        else sections.delete(sectionId);
        this.#setState({ ...this.#state, editor: { ...editor, selectedSections: sections } });
    }

    newPreset(): void {
        const sectionChoices = this.#host.configuration.sectionChoices();
        const selected = new Set(sectionChoices.filter((choice) => choice.eligible && choice.hydrated).map((choice) => choice.id));
        this.#setState({ ...this.#state, editor: createPresetEditorDraft('create', null, selected), sectionChoices });
    }

    editPreset(actionElement: HTMLElement, mode: 'rename' | 'replace'): void {
        const record = this.#findRecord(readPresetId(actionElement));
        if (!record || this.#state.stale) return;
        const sectionChoices = this.#host.configuration.sectionChoices();
        this.#setState({ ...this.#state, editor: createPresetRecordEditorDraft(mode, clonePresetRecord(record, this.#sectionIds), sectionChoices), sectionChoices });
    }

    cancelEditor(): void {
        this.#setState({ ...this.#state, editor: null });
    }

    reviewEditor(): void {
        const editor = this.#state.editor;
        const record = editor?.targetId ? this.#findRecord(editor.targetId) : null;
        if (!editor || editor.mode === 'create' || !record) return;
        this.#setState({ ...this.#state, editor: createPresetRecordEditorDraft(editor.mode, clonePresetRecord(record, this.#sectionIds), this.#state.sectionChoices) });
    }

    submitEditor(): void {
        const editor = this.#state.editor;
        const { contracts } = this.#definition.scope;
        if (!editor || !contracts.isNameValid(editor.name) || editor.nameConflict || !this.#nameTracker.isValid() || editor.targetUnavailable || editor.reviewRequired || this.#state.stale) return;
        const release = this.#host.acquireOperation();
        if (!release) return;
        const captured = { ...editor, selectedSections: new Set(editor.selectedSections) };
        let request: PresetMutationRequest<SectionId> | null = null;
        try {
            const name = contracts.requireName(captured.name);
            if (captured.mode === 'rename') {
                if (!captured.targetId || !captured.expectedRevision) throw new Error('Rename preset target is unavailable.');
                request = { type: 'rename', presetId: captured.targetId, expectedRevision: captured.expectedRevision, name };
            } else {
                const snapshot = this.#host.configuration.snapshot(captured.selectedSections);
                if (snapshot.status === 'invalid') throw new Error(snapshot.message);
                if (snapshot.prunedValues.length > 0) this.#host.show(i18n.t('presets.library.editor.prunedValues', { count: snapshot.prunedValues.length }), 'warning');
                request = captured.mode === 'create' ? { type: 'create', name, sections: clonePresetSections(snapshot.sections, this.#sectionIds) } : this.#replaceRequest(captured, name, snapshot.sections);
            }
        } catch (error) {
            release();
            reportPresetActionFailure(this.#definition.diagnosticsModule, ensureError(error), 'Preset editor preparation failed', 'failed', (message) => this.#host.show(message, 'error'));
        }
        if (!request) return;
        this.#runMutation(`${this.#definition.operationPrefix}:${request.type}`, request, release);
    }

    removePreset(actionElement: HTMLElement): void {
        const record = this.#findRecord(readPresetId(actionElement));
        if (!record || this.#state.stale) return;
        const release = this.#host.acquireOperation();
        if (!release) return;
        const captured = clonePresetRecord(record, this.#sectionIds);
        const session = this.#session;
        void requireDialogsService()
            .showConfirmation({ owner: this.#host.owner, title: i18n.t('presets.library.deleteTitle'), message: i18n.t('presets.library.deleteMessage', { name: captured.name }), irreversible: true, confirmText: i18n.t('common.delete'), cancelText: i18n.t('common.cancel'), variant: 'delete' })
            .then((confirmed) => {
                if (!confirmed || session !== this.#session) {
                    release();
                    return;
                }
                this.#runMutation(`${this.#definition.operationPrefix}:delete`, { type: 'delete', presetId: captured.id, expectedRevision: captured.revision }, release);
            })
            .catch((error) => {
                release();
                reportPresetActionFailure(this.#definition.diagnosticsModule, error, 'Preset delete confirmation failed', 'failed', (message) => this.#host.show(message, 'error'));
            });
    }

    applyPreset(actionElement: HTMLElement): void {
        const record = this.#findRecord(readPresetId(actionElement));
        if (!record || !record.applicable || this.#state.stale) return;
        const release = this.#host.acquireOperation();
        if (!release) return;
        const session = this.#session;
        const captured = clonePresetRecord(record, this.#sectionIds);
        void executePresetApply({ definition: this.#definition, owner: this.#host.owner, record: captured, configuration: this.#host.configuration, isSessionActive: () => session === this.#session, show: (message, type) => this.#host.show(message, type) })
            .catch((error) => reportPresetActionFailure(this.#definition.diagnosticsModule, error, 'Preset application scheduling failed', 'apply', (message) => this.#host.show(message, 'error')))
            .finally(release);
    }

    hasOpenEditor(): boolean {
        return this.#state.editor !== null;
    }

    #runMutation(operationId: string, request: PresetMutationRequest<SectionId>, release: () => void): void {
        const session = this.#session;
        const authority = getStreamResources().getReconciliationSnapshot(this.#definition.scope.resource);
        this.#setState({ ...this.#state, operationPending: true });
        void this.#host
            .runTask<PresetMutationResult<SectionId>>(operationId, () => executePresetMutation(this.#definition, this.#host.api, request))
            .then((result) => {
                if (result) this.#settleMutation(request, result, session === this.#session, authority);
            })
            .catch((error) => reportPresetActionFailure(this.#definition.diagnosticsModule, error, 'Preset mutation scheduling failed', 'failed', (message) => this.#host.show(message, 'error')))
            .finally(() => {
                release();
                if (session === this.#session) this.#setState({ ...this.#state, operationPending: this.#host.isOperationPending() });
            });
    }

    #settleMutation(request: PresetMutationRequest<SectionId>, result: PresetMutationResult<SectionId>, sessionActive: boolean, authority: ResourceReconciliationSnapshot): void {
        const { scope, diagnosticsModule } = this.#definition;
        if (result.status === 'failed') errorHandler.error(diagnosticsModule, 'Preset mutation failed', result.error);
        if (result.status === 'committed') {
            scope.invalidation.publish(false);
            if (!sessionActive) return;
            const project = hasSameResourceAuthority(authority, getStreamResources().getReconciliationSnapshot(scope.resource));
            this.refresh();
            const records = !project ? this.#state.records : result.record ? reconcileCommittedPresetRecord(this.#state.records, result.record, this.#sectionIds) : this.#state.records.filter((record) => record.id !== ('presetId' in request ? request.presetId : ''));
            this.#setState({ ...this.#state, records, editor: null, stale: true });
            this.#host.show(i18n.t('presets.library.saved'), 'success');
            return;
        }
        if (!sessionActive) return;
        const editor = this.#state.editor;
        if (result.status === 'name_conflict' && editor) this.#setState({ ...this.#state, editor: { ...editor, nameConflict: true } });
        else if (result.status === 'revision_conflict' && editor) this.#setState({ ...this.#state, editor: { ...editor, reviewRequired: true } });
        else if (result.status === 'not_found' && editor && 'presetId' in request && editor.targetId === request.presetId) this.#setState({ ...this.#state, editor: null });
        this.#host.show(translatePresetMutationFailure(result.status), result.status === 'ambiguous' ? 'warning' : 'error');
        if (result.status === 'revision_conflict' || result.status === 'not_found' || result.status === 'ambiguous') this.refresh();
    }

    #replaceRequest(editor: PresetEditorDraft<SectionId>, name: string, sections: PresetSections<SectionId>): PresetMutationRequest<SectionId> {
        if (!editor.targetId || !editor.expectedRevision) throw new Error('Replace preset target is unavailable.');
        return { type: 'replace', presetId: editor.targetId, expectedRevision: editor.expectedRevision, name, sections: clonePresetSections(sections, this.#sectionIds) };
    }

    #handleInvalidation(): void {
        this.#setState({ ...this.#state, stale: this.#state.records.length > 0 });
        this.refresh();
    }

    #findRecord(presetId: string | null): PresetRecord<SectionId> | null {
        return presetId ? (this.#state.records.find((record) => record.id === presetId) ?? null) : null;
    }

    #setState(state: PresetLibraryViewState<SectionId>): void {
        this.#state = state;
        this.#renderFrame.queue(() => {
            if (this.#unsubscribe) {
                renderPresetLibrary(this.#definition, this.#host.root, this.#state);
                this.#syncNameFieldState();
            }
        });
    }

    #syncNameFieldState(): void {
        const editor = this.#state.editor;
        if (!editor) {
            this.#nameTracker.clearAll();
            return;
        }
        this.#nameTracker.update('preset-name', { currentValue: editor.name, originalValue: editor.originalName });
        const message = editor.nameConflict ? i18n.t('presets.library.errors.name_conflict') : editor.name.length > 0 && !this.#definition.scope.contracts.isNameValid(editor.name) ? i18n.t('presets.library.editor.nameInvalid') : null;
        this.#nameTracker.setInvalid('preset-name', message);
    }
}

export { PresetLibraryController };
