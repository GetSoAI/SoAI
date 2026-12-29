/* SoAI - Plugins feature clone modal manager [frontend/assets/ts/features/plugins/modals/CloneModalManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { OperationProgressReporter } from '@core/operationprogress/types.ts';
import type { ClonePort } from '@core/api/contracts/pluginManagementContracts.ts';
import { isPresentationOwnerActive } from '@core/presentationOwner.ts';
import { readBoundedPositiveIntegerTextOrNullValue } from '@core/types/payloadNumberReaders.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { requireButtonElement, requireInputElement } from '@core/dom/typedElements.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiId, modalUiSelector } from '@core/modals/uiIds.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import { validateClassNames } from '@core/ui/classNames.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { CLONE_PLUGIN_MODAL_ID } from '@features/plugins/modals/clonePluginModal.ts';
import { executePluginCloneAction, reportCloneFailure } from '@features/plugins/modals/clone/effects.ts';
import { isCloneProgressReporter } from '@features/plugins/modals/clone/guards.ts';
import { createInitialCloneState, isPluginCloneSupported, isValidCloneTargetName, resolveCloneTargetName, resolvePluginDisplayName } from '@features/plugins/modals/clone/service.ts';
import type { CloneManagerOptions, CloneOptions, CloneState } from '@features/plugins/modals/clone/types.ts';
import { renderClonePluginInfoMarkup, renderClonePorts } from '@features/plugins/modals/clone/view.ts';

class CloneModalManager {
    readonly modalId = CLONE_PLUGIN_MODAL_ID;
    readonly #host: CloneManagerOptions['host'];
    private classNames: Pick<Required<CloneManagerOptions['classNames']>, 'disabled'>;
    private security: CloneManagerOptions['security'];
    state: CloneState;
    #cloneProgressReporter: OperationProgressReporter | null = null;
    #cloneInProgress = false;
    readonly #getClonePorts: CloneManagerOptions['getClonePorts'];
    #ports: ClonePort[] | null = null;
    #listenerDisposers: Array<() => void> = [];

    constructor({ host, classNames, security, getClonePorts }: CloneManagerOptions) {
        if (!host) {
            throw new Error('CloneManager requires a host');
        }
        this.#host = host;
        this.#getClonePorts = getClonePorts;
        this.state = createInitialCloneState();
        this.classNames = validateClassNames(classNames, ['disabled'], 'CloneManager');
        if (!security) {
            throw new Error('CloneManager requires a security module');
        }
        this.security = security;
    }

    #requireCloneProgressReporter(): OperationProgressReporter {
        if (this.#cloneProgressReporter) {
            return this.#cloneProgressReporter;
        }
        const candidate = this.#host.execution.createOperationProgressReporter(modalUiId(this.modalId, 'progress-container'), {
            cancelSelector: null,
            showCancel: false
        });
        if (!isCloneProgressReporter(candidate)) {
            throw new Error('CloneManager requires a valid progress reporter');
        }
        this.#cloneProgressReporter = candidate;
        return this.#cloneProgressReporter;
    }

    #disposeListeners(): void {
        if (!this.#listenerDisposers.length) {
            return;
        }
        for (const dispose of this.#listenerDisposers) {
            try {
                dispose();
            } catch (error) {
                const runtimeError = ensureError(error);
                errorHandler.warn('CloneManager', 'Clone listener dispose failed', runtimeError);
            }
        }
        this.#listenerDisposers = [];
    }

    #hasActiveCloneOperations(): boolean {
        return this.#cloneProgressReporter?.hasActiveOperations() === true;
    }

    #clearCloneModal(): void {
        this.#disposeListeners();
        this.#cloneProgressReporter?.destroy();
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const infoContainer = this.#host.view.optionalHTMLElement(modalUiSelector(this.modalId, 'plugin-info'), modalRoot);
        if (infoContainer) {
            infoContainer.replaceChildren();
        }
        const progressContainer = this.#host.view.optionalHTMLElement(modalUiSelector(this.modalId, 'progress-container'), modalRoot);
        if (progressContainer) {
            progressContainer.replaceChildren();
        }
        this.#ports = null;
        this.state.currentCloningPlugin = null;
        this.#cloneProgressReporter = null;
    }

    onModalClosed(): void {
        this.#disposeListeners();
        if (this.#hasActiveCloneOperations()) {
            return;
        }
        this.#clearCloneModal();
    }

    disposeForPageDestroy(): void {
        this.#clearCloneModal();
    }

    setCloneControlDisabled(element: HTMLButtonElement | HTMLInputElement, disabled: boolean): void {
        setControlDisabledState(element, disabled);
        this.#host.view.toggleClassName(element, this.classNames.disabled, disabled);
    }

    openCloneModal = (plugin: PluginRecord): void => {
        if (!plugin?.name) {
            throw new Error('CloneManager requires a plugin with a name');
        }
        if (this.#host.policy.isPluginIncompatible(plugin)) {
            this.#host.policy.notifyPluginIncompatible(plugin);
            return;
        }
        if (!isPluginCloneSupported(plugin)) {
            this.#host.policy.showNotification(i18n.t('plugins.notifications.cloneNotSupported'), 'warning');
            return;
        }

        if (this.#cloneInProgress) {
            this.#host.policy.showNotification(i18n.t('plugins.loading.cloningPlugin'), 'info');
            return;
        }
        this.#ports = null;
        this.state.currentCloningPlugin = plugin;
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);

        const titleElement = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'title'), modalRoot);
        this.#host.view.updateText(
            titleElement,
            i18n.t('plugins.modal.clonePlugin.titleFormat', {
                plugin: this.#host.policy.formatPluginName(plugin.name)
            })
        );

        const pluginStatus = this.#host.policy.getPluginStatus(plugin);
        const displayName = resolvePluginDisplayName(plugin, this.#host.policy.formatPluginName);
        const infoContainer = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'plugin-info'), modalRoot);
        this.#host.view.updateHTML(
            infoContainer,
            renderClonePluginInfoMarkup({
                modalId: this.modalId,
                plugin,
                host: this.#host,
                security: this.security,
                pluginStatus,
                displayName
            })
        );

        const infoLed = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'info-led'), infoContainer);
        if (!(infoLed instanceof HTMLElement)) {
            throw new Error('CloneManager info LED must be an HTMLElement');
        }
        this.#host.policy.statusManager.updateIndicator(infoLed, pluginStatus);

        this.#disposeListeners();
        for (const control of ['plugin-toggle', 'models-toggle', 'custom-name-toggle']) {
            const toggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, control), 'CloneManager option toggle', modalRoot);
            this.#listenerDisposers.push(this.#host.view.on(toggle, 'change', (event: Event) => this.#handleCloneOptionChange(event)));
        }

        this.resetCloneModalState();
        this.#host.view.modals.open(this.modalId, { owner: this.#host.owner });
        const controller = new AbortController();
        this.#listenerDisposers.push(() => controller.abort());
        void this.#loadPorts(plugin.name, controller.signal).catch((error) => {
            if (controller.signal.aborted || !isPresentationOwnerActive(this.#host.owner)) return;
            reportCloneFailure(this.#host, ensureError(error));
            this.#host.view.modals.close(this.modalId);
        });
    };

    async #loadPorts(pluginName: string, signal: AbortSignal): Promise<void> {
        const ports = await this.#getClonePorts(pluginName, { signal });
        if (signal.aborted || !isPresentationOwnerActive(this.#host.owner)) return;
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const container = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'ports'), modalRoot);
        this.#host.view.updateHTML(container, renderClonePorts(this.modalId, ports));
        this.#ports = ports;
        setPresenceHidden(container, ports.length === 0);
        this.#syncCloneControls();
    }

    resetCloneModalState(): void {
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const clonePluginToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'plugin-toggle'), 'CloneManager clone plugin toggle', modalRoot);
        const cloneModelsToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'models-toggle'), 'CloneManager clone models toggle', modalRoot);
        const customNameToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'custom-name-toggle'), 'CloneManager custom name toggle', modalRoot);
        const nameInput = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'name-input'), 'CloneManager name input', modalRoot);
        const nameInputContainer = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'name-input-container'), modalRoot);
        const hasActiveCloneOperations = this.#hasActiveCloneOperations();

        clonePluginToggle.checked = false;
        cloneModelsToggle.checked = false;
        customNameToggle.checked = false;
        nameInput.value = '';

        setPresenceHidden(nameInputContainer, true, { animate: false });
        this.#syncCloneControls();
        if (!hasActiveCloneOperations) {
            this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'progress-container'), modalRoot).replaceChildren();
        }
    }

    #syncCloneControls(): void {
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const clonePluginToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'plugin-toggle'), 'CloneManager clone plugin toggle', modalRoot);
        const busy = this.#cloneInProgress || this.#hasActiveCloneOperations();
        for (const control of ['plugin-toggle', 'models-toggle', 'custom-name-toggle', 'name-input', ...(this.#ports ?? []).map((_port, index) => `port-${index}`)]) {
            const input = requireInputElement(this.#host.view, modalUiSelector(this.modalId, control), 'CloneManager option', modalRoot);
            this.setCloneControlDisabled(input, busy);
        }
        const startButton = requireButtonElement(this.#host.view, modalUiSelector(this.modalId, 'start'), 'CloneManager start button', modalRoot);
        this.setCloneControlDisabled(startButton, busy || !clonePluginToggle.checked || this.#ports === null);
        this.#host.view.updateText(startButton, this.#ports === null ? i18n.t('plugins.modal.config.loading') : i18n.t('plugins.modal.clonePlugin.clone'));
    }

    #handleCloneOptionChange(event: Event): void {
        if (!(event.target instanceof HTMLInputElement)) {
            throw new Error('CloneManager option requires an input event target');
        }
        if (this.#cloneInProgress) return;
        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const clonePluginToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'plugin-toggle'), 'CloneManager clone plugin toggle', modalRoot);
        const customNameToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'custom-name-toggle'), 'CloneManager custom name toggle', modalRoot);
        if (event.target === clonePluginToggle && !clonePluginToggle.checked) {
            requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'models-toggle'), 'CloneManager clone models toggle', modalRoot).checked = false;
            customNameToggle.checked = false;
        } else if (event.target.checked) {
            clonePluginToggle.checked = true;
        }
        const nameInputContainer = this.#host.view.requireHTMLElement(modalUiSelector(this.modalId, 'name-input-container'), modalRoot);
        setPresenceHidden(nameInputContainer, !customNameToggle.checked);
        this.#syncCloneControls();
        if (event.target === customNameToggle && customNameToggle.checked) {
            requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'name-input'), 'CloneManager name input', modalRoot).focus();
        }
    }

    async handleStartClone(): Promise<void> {
        const plugin = this.state.currentCloningPlugin;
        if (!plugin) {
            throw new Error('CloneManager requires an active cloning plugin');
        }

        const modalRoot = this.#host.view.modals.requireElement(this.modalId);
        const cloneModelsToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'models-toggle'), 'CloneManager clone models toggle', modalRoot);
        const customNameToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'custom-name-toggle'), 'CloneManager custom name toggle', modalRoot);
        const nameInput = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'name-input'), 'CloneManager name input', modalRoot);

        const clonePluginToggle = requireInputElement(this.#host.view, modalUiSelector(this.modalId, 'plugin-toggle'), 'CloneManager clone plugin toggle', modalRoot);
        if (!this.#ports || !clonePluginToggle.checked || this.#cloneInProgress || this.#hasActiveCloneOperations()) return;

        const cloneModels = cloneModelsToggle.checked === true;
        const useCustomName = customNameToggle.checked === true;
        const targetName = resolveCloneTargetName(useCustomName, nameInput.value);

        if (useCustomName && (!targetName || !isValidCloneTargetName(targetName))) {
            this.#host.policy.showNotification(i18n.t('plugins.notifications.cloneInvalidName'), 'warning');
            return;
        }

        const overrides = new Map<string, number>();
        const reserved = new Set(this.#ports.map((port) => port.source));
        for (const [index, port] of this.#ports.entries()) {
            const input = requireInputElement(this.#host.view, modalUiSelector(this.modalId, `port-${index}`), 'Clone port', modalRoot);
            const value = readBoundedPositiveIntegerTextOrNullValue(input.value, 65535);
            if (value === null || reserved.has(value)) {
                input.focus();
                this.#host.policy.showNotification(i18n.t('plugins.errors.clonePort'), 'warning');
                return;
            }
            reserved.add(value);
            overrides.set(port.name, value);
        }
        await this.startPluginClone(plugin, { cloneModels, targetName, fieldOverrides: overrides.size ? Object.fromEntries(overrides) : null });
    }

    private async startPluginClone(plugin: PluginRecord, cloneOptions: CloneOptions): Promise<void> {
        this.#cloneInProgress = true;
        try {
            this.#syncCloneControls();
            await executePluginCloneAction({
                host: this.#host,
                plugin,
                cloneOptions,
                modalId: this.modalId,
                progressReporter: this.#requireCloneProgressReporter()
            });
        } finally {
            this.#cloneInProgress = false;
            if (this.state.currentCloningPlugin) this.#syncCloneControls();
        }
    }
}

export { CloneModalManager };
