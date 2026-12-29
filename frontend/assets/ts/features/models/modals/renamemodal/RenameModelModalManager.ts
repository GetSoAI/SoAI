/* SoAI - Models feature rename model modal manager [frontend/assets/ts/features/models/modals/renamemodal/RenameModelModalManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { readTrimmedInputValue } from '@core/dom/formValues.ts';
import { requireButtonElement, requireInputElement } from '@core/dom/typedElements.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { FieldStateTracker } from '@core/forms/fieldStateTracker.ts';
import { i18n } from '@core/i18n/index.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { resolveModelAlias, resolveModelSourceName } from '@core/models/modelIdentity.ts';
import type { SaveController, SaveUnitResult } from '@core/save/public.ts';
import type { ModelRecord } from '@core/types/modelTypes.ts';
import { MODELS_RENAME_MODEL_MODAL_ID } from '@features/models/modals/constants.ts';
import { clearRenameFormFields } from '@features/models/modals/renamemodal/effects.ts';
import { createRenameModelFieldStateTracker, syncRenameModelFieldState } from '@features/models/modals/renamemodal/fieldState.ts';
import { isModelAliasValid, hasRenameFormChanges, resolveModelUniversalId } from '@features/models/modals/renamemodal/mappers.ts';
import { createModelModalSaveSession } from '@features/models/modals/saveSession.ts';
import type { RenameModelModalHost, RenameModelModalManagerDependencies, RenameModelModalState } from '@features/models/modals/renamemodal/types.ts';

class RenameModelModalManager {
    readonly modalId = MODELS_RENAME_MODEL_MODAL_ID;
    readonly #host: RenameModelModalHost;
    readonly state: RenameModelModalState;
    #fieldState: FieldStateTracker | null = null;
    #save: SaveController | null = null;
    #saveSessionDispose: (() => void) | null = null;
    #listenersScope: LifecycleScope = new LifecycleScope();
    #modalSession = 0;
    #unsubscribeModels: (() => void) | null = null;

    readonly #onSaveClick = (): void => {
        terminateHandledPromise(this.requestSave());
    };

    constructor({ host }: RenameModelModalManagerDependencies) {
        this.#host = host;
        this.state = {
            selectedModel: null,
            originalAlias: ''
        };
    }

    #resetListeners(): void {
        this.#unsubscribeModels?.();
        this.#unsubscribeModels = null;
        this.#listenersScope.abort('rename-model-modal-reset');
    }

    #disposeSaveWiring(): void {
        this.#fieldState?.clearAll();
        this.#fieldState = null;
        this.#saveSessionDispose?.();
        this.#saveSessionDispose = null;
        this.#save = null;
    }

    #clearModalState(clearFields: boolean): void {
        this.#modalSession += 1;
        if (clearFields) {
            const modalRoot = this.#host.modals.requireElement(this.modalId);
            clearRenameFormFields(this.#host, modalRoot);
        }
        this.#disposeSaveWiring();
        this.#resetListeners();
        this.state.selectedModel = null;
        this.state.originalAlias = '';
    }

    showRenameModal(model: ModelRecord): void {
        const universalId = resolveModelUniversalId(model);
        if (!universalId) {
            throw new Error('RenameModelModalManager requires a model universalId');
        }
        const sourceModelName = resolveModelSourceName(model);
        if (!sourceModelName) {
            throw new Error('RenameModelModalManager requires a source model identifier');
        }
        this.#resetListeners();
        this.#disposeSaveWiring();
        this.#modalSession += 1;
        const modalSession = this.#modalSession;
        const { signal } = this.#listenersScope.begin('rename-model-modal-open');

        const modalRoot = this.#host.modals.requireElement(this.modalId);
        const modalTitle = this.#host.requireHTMLElement(modalUiSelector(this.modalId, 'title'), modalRoot);
        const sourceName = this.#host.requireHTMLElement(modalUiSelector(this.modalId, 'source-model-id'), modalRoot);
        const aliasInput = requireInputElement(this.#host, modalUiSelector(this.modalId, 'alias-input'), 'RenameModelModalManager alias input', modalRoot);
        const saveButton = requireButtonElement(this.#host, modalUiSelector(this.modalId, 'save'), 'RenameModelModalManager save button', modalRoot);

        this.state.selectedModel = model;
        this.state.originalAlias = resolveModelAlias(model);

        this.#host.updateText(modalTitle, i18n.t('models.modal.rename.title'));
        this.#host.updateText(sourceName, sourceModelName);
        this.#host.setUIValue(aliasInput, this.state.originalAlias, { attribute: 'value' });
        this.#fieldState = createRenameModelFieldStateTracker(modalRoot, aliasInput, () => this.state.originalAlias);

        const saveSession = createModelModalSaveSession({
            owner: this.#host.owner,
            host: this.#host,
            modal: modalRoot,
            modalId: this.modalId,
            presenter: this.#host.modals,
            headerContextId: 'rename-model',
            requestContextLabel: 'Rename model save',
            resolveSaveButtons: () => [saveButton],
            isValid: () => this.state.selectedModel !== null && isModelAliasValid(readTrimmedInputValue(aliasInput)),
            hasChanges: () => hasRenameFormChanges(readTrimmedInputValue(aliasInput), this.state.originalAlias),
            save: async () => await this.#applyRenameSave(modalSession),
            busyRoots: [modalRoot]
        });
        this.#save = saveSession.save;
        this.#saveSessionDispose = saveSession.dispose;

        const updateModalState = (): void => {
            const aliasValue = readTrimmedInputValue(aliasInput);
            this.#host.updateText(modalTitle, aliasValue ? i18n.t('models.modal.rename.titlePreview', { alias: aliasValue }) : i18n.t('models.modal.rename.title'));
            syncRenameModelFieldState(this.#fieldState);
            this.#save?.notifyChanged();
        };
        aliasInput.addEventListener('input', updateModalState, { signal });
        saveButton.addEventListener('click', this.#onSaveClick, { signal });
        updateModalState();
        this.#unsubscribeModels = this.#host.subscribeModels((models) => {
            if (modalSession !== this.#modalSession || this.#save?.isSaving()) return;
            const currentModel = models.find((candidate) => resolveModelUniversalId(candidate) === universalId) ?? null;
            const dirty = hasRenameFormChanges(readTrimmedInputValue(aliasInput), this.state.originalAlias);
            this.state.selectedModel = currentModel;
            if (currentModel) {
                this.state.originalAlias = resolveModelAlias(currentModel);
                if (!dirty) this.#host.setUIValue(aliasInput, this.state.originalAlias, { attribute: 'value' });
            }
            updateModalState();
        });

        this.#host.modals.open(this.modalId, { owner: this.#host.owner });
    }

    async requestSave(): Promise<void> {
        if (!this.#save) {
            throw new Error('RenameModelModalManager requestSave requires an active SaveController');
        }
        await this.#save.requestSave();
    }

    async #applyRenameSave(modalSession: number): Promise<SaveUnitResult> {
        const selectedModel = this.state.selectedModel;
        if (!selectedModel) {
            throw new Error('RenameModelModalManager save requires an active model');
        }
        const universalId = resolveModelUniversalId(selectedModel);
        if (!universalId) {
            throw new Error('RenameModelModalManager requires a model universalId');
        }
        const modalRoot = this.#host.modals.requireElement(this.modalId);
        const aliasInput = requireInputElement(this.#host, modalUiSelector(this.modalId, 'alias-input'), 'RenameModelModalManager alias input', modalRoot);
        const nextAlias = readTrimmedInputValue(aliasInput);
        const isAliasUpdate = Boolean(nextAlias);
        try {
            if (isAliasUpdate) {
                await this.#host.runWithBoundary('models:renameModel', async () =>
                    this.#host.modelActions.updateAlias(universalId, {
                        displayName: nextAlias
                    })
                );
            } else {
                await this.#host.runWithBoundary('models:removeModelAlias', async () => this.#host.modelActions.removeAlias(universalId));
            }
        } catch (error) {
            const runtimeError = ensureError(error);
            if (modalSession === this.#modalSession) {
                if (isAliasUpdate) {
                    this.#host.showNotification(i18n.t('models.notifications.aliasUpdateFailed'), 'error');
                } else {
                    this.#host.showNotification(i18n.t('models.notifications.aliasRemoveFailed'), 'error');
                }
            }
            throw runtimeError;
        }
        if (modalSession !== this.#modalSession) {
            return;
        }
        this.state.originalAlias = nextAlias;
        syncRenameModelFieldState(this.#fieldState);
        this.#save?.notifyChanged();
        try {
            await this.#host.runWithBoundary('models:refreshRenamedModelCollection', async () => this.#host.refreshModelsCollection());
        } catch (error) {
            const runtimeError = ensureError(error);
            if (modalSession !== this.#modalSession || isAbortError(runtimeError)) return;
            errorHandler.warn('RenameModelModalManager', 'Catalog refresh failed after saving the model name', runtimeError);
            this.#host.showNotification(i18n.t('models.notifications.aliasSavedRefreshFailed'), 'warning');
            return { type: 'continue-degraded' };
        }
        if (modalSession !== this.#modalSession) return;
        if (isAliasUpdate) {
            this.#host.showNotification(i18n.t('models.notifications.aliasUpdateSuccess', { model: resolveModelSourceName(selectedModel) }), 'success');
        } else {
            this.#host.showNotification(i18n.t('models.notifications.aliasRemoveSuccess', { model: resolveModelSourceName(selectedModel) }), 'success');
        }
        if (readTrimmedInputValue(aliasInput) !== nextAlias) {
            return;
        }
        this.#host.modals.close(this.modalId);
    }

    onModalClosed(): void {
        this.#clearModalState(true);
    }

    disposeForPageDestroy(): void {
        this.#clearModalState(true);
    }
}

export { RenameModelModalManager };
