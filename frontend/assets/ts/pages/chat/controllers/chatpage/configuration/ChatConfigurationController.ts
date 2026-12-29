/* SoAI - Chat configuration modal session ownership [frontend/assets/ts/pages/chat/controllers/chatpage/configuration/ChatConfigurationController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireModalPresenter } from '@core/modals/modalPresenter.ts';
import { bindAvatarUploadEvents, bindChatConfigurationModalParameterEvents, CHAT_CONFIGURATION_MODAL_ID, CHAT_MCP_DEFAULT_TOOLS_MODAL_ID, CHAT_PRESET_LIBRARY_DEFINITION, CHAT_SELECTORS, CHAT_CONFIGURATION_TAB_DEFINITIONS, resolveChatConfigurationTabLabel, openChatToolCallOutputModal, resolveChatConfigurationTabId, type ChatConfigurationModalBindingsHost } from '@features/chat/public.ts';
import { isConversationAuthorityLocked } from '@core/chat/conversationAuthorityLock.ts';
import { beginChatConfigurationModalOpen, invalidateChatConfigurationModalOpen } from '@pages/chat/controllers/chatConfigurationModalOpenController.ts';
import { createChatConfigurationTabsHost } from '@pages/chat/controllers/chatConfigurationTabsHostController.ts';
import type { ChatRootEventsHost } from '@pages/chat/controllers/page/events/contracts.ts';
import { disposeChatConfigurationTabs, type ChatConfigurationTabsHost } from '@pages/chat/widgets/chatconfigurationtabs/ChatConfigurationTabsController.ts';
import { MemoryLibraryController } from '@pages/chat/widgets/memorytab/service.ts';
import { bindPresetLibraryInputs } from '@core/presets/library/inputs.ts';
import { PresetLibraryController } from '@core/presets/library/PresetLibraryController.ts';
import type { ChatPresetSectionId } from '@core/api/contracts/webuiChatPresetContracts.ts';
import { ChatPresetSectionAdapterRegistry } from '@pages/chat/controllers/chatconfigurationcontroller/adapters.ts';
import { bindChatConfigurationInputs, bindChatConfigurationModalEvents } from '@pages/chat/controllers/chatpage/configuration/events.ts';
import type { ChatConfigurationDependencies } from '@pages/chat/controllers/chatpage/configuration/contracts.ts';
import { ChatConfigurationDestinationController, type ChatConfigurationDestination } from '@pages/chat/controllers/chatpage/configuration/ChatConfigurationDestinationController.ts';

class ChatConfigurationController {
    readonly #page: ChatConfigurationDependencies;
    readonly #destinations: ChatConfigurationDestinationController;
    #memoryLibrary: MemoryLibraryController | null = null;
    #inputDisposer: (() => void) | null = null;
    #tabsHost: ChatConfigurationTabsHost | null = null;
    #presetLibrary: PresetLibraryController<ChatPresetSectionId> | null = null;
    #sessionAbort: AbortController | null = null;

    constructor(page: ChatConfigurationDependencies) {
        this.#page = page;
        this.#destinations = new ChatConfigurationDestinationController({
            pageResources: page.pageResources,
            isAuthorityLocked: () => isConversationAuthorityLocked(page.conversationView.current()),
            getTabs: () => page.layout.getTabs(),
            setStoredTab: (tabId) => page.configurationRuntime.requireConfiguration().setActiveTab(tabId),
            openModal: () => page.composerSurface.requireUi().toggleConfiguration(true)
        });
    }

    dispose(): void {
        this.#destinations.dispose();
        this.#resetSessionState();
        this.#memoryLibrary?.dispose();
        this.#memoryLibrary = null;
        this.#presetLibrary?.dispose();
        this.#presetLibrary = null;
        this.#tabsHost = null;
    }

    bindEvents(rootElement: HTMLElement, signal: AbortSignal, getRootEventsHost: () => ChatRootEventsHost | null): void {
        this.#resetSessionState();
        bindChatConfigurationModalEvents(
            {
                owner: this.#page.services.mountScope,
                configuration: this.#page.configurationRuntime.requireConfiguration(),
                hasPresetDraft: () => this.#presetLibrary?.hasOpenEditor() === true,
                handleModelAction: (actionElement) => this.handleModelAction(actionElement),
                openConfiguration: (modal) => this.#open(modal),
                closeConfiguration: () => this.#close(),
                localizeConfiguration: () => this.refreshLocalization(),
                setDefaultToolsExpanded: (expanded) => this.#setDefaultToolsExpanded(expanded)
            },
            signal,
            getRootEventsHost
        );
        bindAvatarUploadEvents(this.#createModalBindingsHost(), { inputsRoot: rootElement, resolvePreviewRoot: () => this.#resolveOpenConfigurationModal() }, signal);
    }

    refreshLocalization(): void {
        if (!this.#sessionAbort || this.#sessionAbort.signal.aborted) return;
        this.#page.layout.getTabs()?.updateTabLabels(CHAT_CONFIGURATION_TAB_DEFINITIONS.map((tab) => ({ id: tab.id, label: resolveChatConfigurationTabLabel(tab.id) })));
        this.#page.configurationRuntime.optionalConversationSettings()?.refreshLocalization();
        this.#memoryLibrary?.refreshLocalization();
        this.#presetLibrary?.refreshLocalization();
    }

    openMemoryProfile(): void {
        void this.#page.runtimeServices.firstRunModals.open('chatMemoryProfile', 'manual', this.#page.services.mountScope).catch((error): void => {
            errorHandler.error('ChatPage', 'Failed to open chat memory profile modal', ensureError(error));
            this.#page.feedback.show(i18n.t('chat.configuration.notifications.loadFailed'), 'error');
        });
    }

    openTab(tabId: string): void {
        this.openDestination({ tabId: resolveChatConfigurationTabId(tabId) });
    }

    openDestination(destination: ChatConfigurationDestination): void {
        this.#destinations.open(destination);
    }

    async openToolCallOutput(inputArguments: { conversationId: string; callId: string; assistantTurnTimestamp: number; modelVariantIndex: number }): Promise<void> {
        await openChatToolCallOutputModal(
            {
                owner: this.#page.services.mountScope,
                runWithBoundary: (name, task) => this.#page.pageLifecycle.run(name, task),
                hasClipboardSupport: () => this.#page.services.hasClipboardSupport(),
                copyToClipboard: (text, options) => this.#page.services.copyToClipboard(text, options),
                showNotification: (message, type) => this.#page.feedback.show(message, type)
            },
            inputArguments
        );
    }

    memoryAction(element: HTMLElement): void {
        this.#requireMemoryLibrary().handleAction(element);
    }

    async refreshMemoryTab(): Promise<boolean> {
        if (!requireModalPresenter().isOpen(CHAT_CONFIGURATION_MODAL_ID)) return false;
        this.#requireMemoryLibrary().activate();
        return true;
    }

    #requireMemoryLibrary(): MemoryLibraryController {
        if (!this.#memoryLibrary)
            this.#memoryLibrary = new MemoryLibraryController({
                owner: this.#page.services.mountScope,
                root: requireModalPresenter().requireElement(CHAT_CONFIGURATION_MODAL_ID),
                api: this.#page.api.webui.memory,
                openProfile: () => this.openMemoryProfile(),
                runTask: (operation, task) => this.#page.taskScope.run(operation, task),
                show: (message, type) => this.#page.feedback.show(message, type)
            });
        return this.#memoryLibrary;
    }

    handleModelAction(actionElement: HTMLElement): void {
        this.#page.taskScope.run('chat:configurationModelControl', async () => {
            await this.#page.configurationRuntime.requireConfiguration().modelControl.handleAction(actionElement);
        });
    }

    resetPresets(): void {
        this.#requirePresetLibrary().resetLibrary();
    }
    newPreset(): void {
        this.#requirePresetLibrary().newPreset();
    }

    applyPreset(actionElement: HTMLElement): void {
        this.#requirePresetLibrary().applyPreset(actionElement);
    }

    replacePreset(actionElement: HTMLElement): void {
        this.#requirePresetLibrary().editPreset(actionElement, 'replace');
    }

    renamePreset(actionElement: HTMLElement): void {
        this.#requirePresetLibrary().editPreset(actionElement, 'rename');
    }

    removePreset(actionElement: HTMLElement): void {
        this.#requirePresetLibrary().removePreset(actionElement);
    }

    submitPresetEditor(): void {
        this.#requirePresetLibrary().submitEditor();
    }

    cancelPresetEditor(): void {
        this.#requirePresetLibrary().cancelEditor();
    }

    reviewPresetEditor(): void {
        this.#requirePresetLibrary().reviewEditor();
    }

    #open(modal: HTMLElement): void {
        const bindings = this.#createModalBindingsHost();
        this.#resetSessionState();
        this.#inputDisposer = bindChatConfigurationModalParameterEvents(bindings, modal);
        this.#setConfigurationToggleActive(true);
        this.#page.configurationRuntime.requireConfiguration().beginConfigurationEdit();
        const sessionAbort = new AbortController();
        this.#sessionAbort = sessionAbort;
        bindChatConfigurationInputs(
            {
                handleModelSearchInput: (input) => this.#page.configurationRuntime.requireConfiguration().modelControl.handleSearchInput(input),
                closeModelMenu: () => this.#page.configurationRuntime.requireConfiguration().modelControl.closeMenu(),
                updateMemorySearch: (value) => this.#requireMemoryLibrary().updateSearch(value)
            },
            modal,
            sessionAbort.signal
        );
        bindPresetLibraryInputs(CHAT_PRESET_LIBRARY_DEFINITION, modal, () => this.#requirePresetLibrary(), sessionAbort.signal);
        this.#requireMemoryLibrary().open(sessionAbort.signal);
        beginChatConfigurationModalOpen({
            host: this.#page,
            tabsHost: this.#requireTabsHost(),
            modalBindingsHost: bindings,
            modal,
            onTabsReady: () => {
                this.#page.configurationRuntime.requireConversationSettings().handleConfigurationOpen();
                this.#page.modelSession.updateUi(modal);
                this.#requirePresetLibrary().open(sessionAbort.signal);
                this.#destinations.handleTabsReady(modal);
            }
        });
    }

    #close(): void {
        this.#destinations.cancel();
        invalidateChatConfigurationModalOpen(this.#page);
        this.#resetSessionState();
        const presenter = requireModalPresenter();
        if (presenter.isOpen(CHAT_MCP_DEFAULT_TOOLS_MODAL_ID)) presenter.close(CHAT_MCP_DEFAULT_TOOLS_MODAL_ID);
        disposeChatConfigurationTabs(this.#requireTabsHost());
        this.#page.configurationRuntime.requireConfiguration().cancelConfigurationEdit();
        this.#setConfigurationToggleActive(false);
        this.#page.configurationRuntime.requireConfiguration().hideHeaderSaveAction();
        this.#page.configurationRuntime.optionalConversationSettings()?.handleConfigurationClose?.();
    }

    #createModalBindingsHost(): ChatConfigurationModalBindingsHost {
        return {
            runUiTask: (operationId, task) => this.#page.taskScope.run(operationId, task),
            applyParameterValueFromElement: (element) => this.#page.composer.applyParameterValueFromElement(element),
            optionalHTMLElement: (selector, context) => {
                const element = dom.resolve(selector, context ?? this.#page.pageDom.resolveContext());
                return element instanceof HTMLElement ? element : null;
            },
            invalidateChatMarkup: (scope) => this.#page.conversationView.invalidate(scope),
            renderCurrentConversation: () => this.#page.conversationView.renderCurrent(),
            showNotification: (message, type) => this.#page.feedback.show(message, type),
            updateText: (target, text) => this.#page.pageDom.updateText(target, text),
            avatarStorage: this.#page.settings.storage,
            getAssistantAvatarIconHtml: () => this.#page.presentation.cachedIcon('model-default', { size: 18, strokeWidth: 1.5 }),
            getUserAvatarIconHtml: () => this.#page.presentation.cachedIcon('user', { size: 18, strokeWidth: 1.5 })
        };
    }

    #requireTabsHost(): ChatConfigurationTabsHost {
        if (!this.#tabsHost) {
            this.#tabsHost = createChatConfigurationTabsHost({
                page: { ...this.#page, layout: this.#page.layout, pageDom: this.#page.pageDom, getConversationSettingsManager: () => this.#page.configurationRuntime.optionalConversationSettings() },
                refreshMemoryTabInBackground: (message) => this.#refreshMemoryTabInBackground(message),
                onTabChange: (tabId) => {
                    this.#destinations.handleTabChange(tabId);
                    if (tabId === 'presets') this.#presetLibrary?.enterTab();
                }
            });
        }
        return this.#tabsHost;
    }

    #refreshMemoryTabInBackground(message: string): void {
        void this.refreshMemoryTab().catch((error): void => errorHandler.error('ChatPage', message, ensureError(error)));
    }

    #resetSessionState(): void {
        this.#sessionAbort?.abort();
        this.#sessionAbort = null;
        this.#presetLibrary?.close();
        this.#memoryLibrary?.close();
        this.#inputDisposer?.();
        this.#inputDisposer = null;
    }

    #requirePresetLibrary(): PresetLibraryController<ChatPresetSectionId> {
        if (!this.#presetLibrary) {
            const configuration = this.#page.configurationRuntime.requireConfiguration();
            const settings = this.#page.configurationRuntime.requireConversationSettings();
            this.#presetLibrary = new PresetLibraryController(CHAT_PRESET_LIBRARY_DEFINITION, {
                owner: this.#page.services.mountScope,
                root: requireModalPresenter().requireElement(CHAT_CONFIGURATION_MODAL_ID),
                api: this.#page.api.webui.chat.presets,
                configuration: new ChatPresetSectionAdapterRegistry(configuration, settings),
                acquireOperation: () => configuration.operationGate().acquire('preset'),
                isOperationPending: () => configuration.operationGate().activeOperation() !== null,
                subscribeOperation: (listener) => configuration.operationGate().subscribe(listener),
                runTask: (operationId, task) => this.#page.taskScope.runResult(operationId, task),
                show: (message, type) => this.#page.feedback.show(message, type)
            });
        }
        return this.#presetLibrary;
    }

    #setConfigurationToggleActive(active: boolean): void {
        for (const element of this.#page.pageDom.query(CHAT_SELECTORS.CONFIGURATION_TOGGLE)) if (element instanceof HTMLElement) element.classList.toggle('is-active', active);
    }

    #setDefaultToolsExpanded(expanded: boolean): void {
        const trigger = dom.resolve(CHAT_SELECTORS.MCP_DEFAULT_TOOLS_TRIGGER, requireModalPresenter().requireElement(CHAT_CONFIGURATION_MODAL_ID));
        if (!(trigger instanceof HTMLElement)) throw new Error(`Chat configuration modal missing required element: ${CHAT_SELECTORS.MCP_DEFAULT_TOOLS_TRIGGER}`);
        trigger.setAttribute('aria-expanded', expanded ? 'true' : 'false');
        if (expanded) this.#page.configurationRuntime.optionalConversationSettings()?.handleMcpDefaultToolsModalOpen?.();
    }

    #resolveOpenConfigurationModal(): HTMLElement | null {
        const presenter = requireModalPresenter();
        return presenter.isOpen(CHAT_CONFIGURATION_MODAL_ID) ? presenter.requireElement(CHAT_CONFIGURATION_MODAL_ID) : null;
    }
}

export { ChatConfigurationController };
export type { ChatConfigurationDependencies };
