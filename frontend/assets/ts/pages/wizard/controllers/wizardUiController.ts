/* SoAI - Wizard UI coordination [frontend/assets/ts/pages/wizard/controllers/wizardUiController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setBackDismissal } from '@core/backDismissal.ts';
import { i18n } from '@core/i18n/index.ts';
import { dom, optionalInput } from '@core/dom/dom.ts';
import { narrowInput, narrowSelect } from '@core/dom/narrowElement.ts';
import { syncFlagSelect } from '@core/ui/dropdown/flagSelect.ts';
import { buildLanguageOptions } from '@core/languageservice/languageOptions.ts';
import { isLicensingOperationInProgress } from '@core/licensing/operationLifecycle.ts';
import { resolveBrowserCountryCode } from '@core/localization/public.ts';
import { waitForElementAnimations } from '@core/pageTransitions.ts';
import { normalizeProgressRatio } from '@core/primitives/progress.ts';
import { scrollElementIntoView } from '@core/scroll.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { LanguageEntryWithCountryCode } from '@core/languageservice/types.ts';
import { getBusyDisabledToken } from '@core/ui/controls/busyDisabledState.ts';
import { syncDeterminateProgress } from '@core/ui/progressWidths.ts';
import { getTooltipText, setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import type { AiSetupWizardStepId, WizardState, WizardStepId } from '@features/wizard/public.ts';
import { isAiSetupWizardStepId } from '@pages/wizard/contracts/constants.ts';
import { requireWizardAccountUi, requireWizardUi } from '@pages/wizard/dom.ts';
import { isWizardAccountFormEligibleForSubmit } from '@pages/wizard/guards/validation.ts';
import type { ProductAccessFlow, WizardAccountUi, WizardUi, WizardViewContext } from '@pages/wizard/types.ts';
import { readProductAccessFlow } from '@pages/wizard/services/productAccessController.ts';

interface WizardLanguageService {
    getLanguage: () => string;
    getAvailableLanguages: () => ReadonlyArray<LanguageEntryWithCountryCode>;
}

interface WizardAiSetupNavigation {
    canContinue(stepId: AiSetupWizardStepId): boolean;
    nextLabel(stepId: AiSetupWizardStepId): string;
    hasReadyModel(): boolean;
}

interface WizardPageUiDependencies {
    readonly state: WizardState;
    readonly aiSetup: WizardAiSetupNavigation;
    requireHTMLElement: (selector: string, context?: ParentNode) => HTMLElement;
    updateStyle: (element: HTMLElement, property: string, value: string) => void;
    toggleClassName: (element: HTMLElement, className: string, value: boolean) => void;
    updateText: (element: HTMLElement, value: string) => void;
    toggleHidden: (element: HTMLElement, hidden: boolean) => void;
    updateProperty: (element: HTMLElement, property: string, value: boolean) => void;
    updateAttribute: (element: HTMLElement, attribute: string, value: string | null) => void;
    getIconSync: (name: string, options: { width: number; height: number }) => TrustedHtml;
    sanitizer: WizardViewContext['sanitizer'];
    languageService: WizardLanguageService;
}

interface ProductAccessNavigation {
    action: 'wizard-activate' | 'wizard-activate-evaluation' | 'wizard-export-offline' | 'wizard-next' | 'wizard-start-evaluation';
    disabled: boolean;
    label: string;
    reason: string;
}

class WizardPageUiController {
    readonly #dependencies: WizardPageUiDependencies;

    #ui: WizardUi | null = null;

    constructor(dependencies: WizardPageUiDependencies) {
        this.#dependencies = dependencies;
    }

    reset(): void {
        if (this.#ui) setBackDismissal(this.#ui.root, null);
        this.#ui = null;
    }

    ensureUi(): WizardUi {
        if (this.#ui) {
            return this.#ui;
        }

        this.#ui = requireWizardUi(this.#dependencies);
        return this.#ui;
    }

    requireAccountUi(): WizardAccountUi {
        return requireWizardAccountUi(this.#dependencies);
    }

    optionalProductKeyInput(ui: WizardUi | null = this.#ui): HTMLInputElement | null {
        return ui === null ? null : optionalInput(dom.resolve('#wizard-product-key', ui.content), 'Wizard product key input');
    }

    syncWelcomeLanguageFlag(content: HTMLElement): void {
        syncFlagSelect(narrowSelect(this.#dependencies.requireHTMLElement('#language-select', content), 'Wizard language select'));
    }

    createViewContext(): WizardViewContext {
        const currentLanguageValue = this.#dependencies.languageService.getLanguage();
        if (typeof currentLanguageValue !== 'string' || !currentLanguageValue.trim()) {
            throw new TypeError('WizardPage: languageService.getLanguage() must return a non-empty string');
        }
        const currentLanguage = currentLanguageValue.trim();
        const languageCandidates = this.#dependencies.languageService.getAvailableLanguages();
        return {
            getIconSync: (name, options) => this.#dependencies.getIconSync(name, { width: options.width, height: options.height }),
            sanitizer: this.#dependencies.sanitizer,
            state: this.#dependencies.state,
            currentLanguage,
            languageOptions: buildLanguageOptions(languageCandidates, currentLanguage),
            aiSetup: null
        };
    }

    async exitStep(ui: WizardUi, signal: AbortSignal): Promise<void> {
        const step = dom.resolve(':scope > .wizard-step', ui.content);
        if (step instanceof HTMLElement) await this.#exit(step, step, 'data-wizard-step-exiting', signal);
    }

    async exitForLanguage(ui: WizardUi, signal: AbortSignal): Promise<void> {
        await this.#exit(ui.root, this.#dependencies.requireHTMLElement('.wizard-card', ui.root), 'data-wizard-language-pending', signal);
    }

    restoreAfterLanguage(ui: WizardUi): void {
        this.#dependencies.updateAttribute(ui.root, 'data-wizard-language-pending', null);
    }

    async #exit(owner: HTMLElement, surface: HTMLElement, attribute: string, signal: AbortSignal): Promise<void> {
        this.#dependencies.updateAttribute(owner, attribute, '');
        dom.flush();
        try {
            await waitForElementAnimations(surface, { signal });
        } catch (error) {
            this.#dependencies.updateAttribute(owner, attribute, null);
            throw error;
        }
    }

    updateProgress(ui: WizardUi): void {
        const current = this.#dependencies.state.stepIndex + 1;
        const total = this.#dependencies.state.totalSteps;
        const ratio = total > 0 ? current / total : 0;
        const percent = normalizeProgressRatio(ratio) ?? 0;
        syncDeterminateProgress({
            fillElement: ui.progressFill,
            progress: percent,
            setStyle: (element, property, value): void => {
                if (!(element instanceof HTMLElement)) {
                    throw new TypeError('Wizard progress fill must be an HTMLElement');
                }
                this.#dependencies.updateStyle(element, property, value);
            }
        });
        this.#dependencies.updateText(ui.progressText, i18n.t('wizard.progress.stepOf', { current, total }));
    }

    syncNavigation(ui: WizardUi, stepId: WizardStepId): void {
        const state = this.#dependencies.state;
        const isBusy = state.isBusy;
        const aiStep = isAiSetupWizardStepId(stepId) ? stepId : null;
        const showBack = stepId !== 'welcome' && stepId !== 'complete' && stepId !== 'ai_sources' && !(state.isAiSetupResume && state.stepIndex === 0);
        const canGoBack = showBack && !isBusy;
        setBackDismissal(ui.root, showBack || isBusy ? () => ui.navBackButton.click() : null);
        const showSkip = aiStep === 'ai_sources' && !state.isAiSetupResume;
        this.#dependencies.toggleHidden(ui.navFinishLaterButton, aiStep === null || showSkip);
        this.#dependencies.updateProperty(ui.navFinishLaterButton, 'disabled', isBusy);
        this.#dependencies.toggleHidden(ui.navSkipButton, !showSkip);
        this.#dependencies.updateProperty(ui.navSkipButton, 'disabled', isBusy);

        this.#dependencies.toggleHidden(ui.navBackButton, !showBack);
        this.#dependencies.updateProperty(ui.navBackButton, 'disabled', !canGoBack);
        ui.navBackButton.toggleAttribute('aria-disabled', !canGoBack);
        const backLabel = i18n.t('wizard.navigation.back');
        this.#dependencies.updateText(ui.navBackButton, backLabel);
        syncAttributeValue(ui.navBackButton, 'aria-label', backLabel);
        if (getTooltipText(ui.navBackButton) !== backLabel) setTooltipText(ui.navBackButton, backLabel);

        ui.navNextButton.toggleAttribute('data-licensing-mutation', stepId === 'product_access');
        const isAccountSubmitBlocked = stepId === 'account' && !this.#isAccountSubmitEligible();
        const declarationBlocked = stepId === 'use' && (this.#dependencies.state.declarationSelection === null || (this.#dependencies.state.declarationSelection === 'personal' && !this.#dependencies.state.attestationConfirmed));
        const selectedProductAccess = stepId === 'product_access' ? this.selectedProductAccessFlow(ui) : null;
        if (stepId === 'product_access') this.#prefillOrganizationCountry(ui, selectedProductAccess);
        const productAccess = stepId === 'product_access' ? this.#productAccessNavigation(ui, isBusy, selectedProductAccess) : null;
        this.#dependencies.toggleHidden(ui.navNextButton, stepId === 'product_access' && selectedProductAccess === null);
        const aiBlocked = aiStep !== null && !this.#dependencies.aiSetup.canContinue(aiStep);
        const isNextDisabled = isBusy || isAccountSubmitBlocked || declarationBlocked || aiBlocked || productAccess?.disabled === true;
        this.#dependencies.updateProperty(ui.navNextButton, 'disabled', isNextDisabled);
        ui.navNextButton.toggleAttribute('aria-disabled', isNextDisabled);

        const label = productAccess?.label ?? (aiStep === null ? this.#getNextLabel(stepId, ui) : this.#dependencies.aiSetup.nextLabel(aiStep));
        syncAttributeValue(ui.navNextButton, 'data-action', productAccess?.action ?? 'wizard-next');
        this.#dependencies.updateText(ui.navNextLabel, label);
        syncAttributeValue(ui.navNextButton, 'aria-label', label);
        if (getTooltipText(ui.navNextButton) !== label) setTooltipText(ui.navNextButton, label);
    }

    syncUseSelection(ui: WizardUi): void {
        const selected = this.#dependencies.state.declarationSelection;
        const personalInput = narrowInput(this.#dependencies.requireHTMLElement('input[name="wizard-use"][value="personal"]', ui.content), 'Personal use choice');
        const organizationInput = narrowInput(this.#dependencies.requireHTMLElement('input[name="wizard-use"][value="organization_commercial"]', ui.content), 'Organization use choice');
        const personalCard = personalInput.closest('.wizard-choice-card');
        const organizationCard = organizationInput.closest('.wizard-choice-card');
        if (!(personalCard instanceof HTMLElement) || !(organizationCard instanceof HTMLElement)) throw new TypeError('Wizard use choice cards are unavailable');
        const attestationRegion = this.#dependencies.requireHTMLElement('.wizard-attestation-region', ui.content);
        const attestationInput = narrowInput(this.#dependencies.requireHTMLElement('#wizard-personal-attestation', attestationRegion), 'Personal use attestation');
        const personalSelected = selected === 'personal';
        const revealAttestation = personalSelected && !attestationRegion.classList.contains('is-expanded');

        this.#dependencies.updateProperty(personalInput, 'checked', selected === 'personal');
        this.#dependencies.updateProperty(organizationInput, 'checked', selected === 'organization_commercial');
        this.#dependencies.toggleClassName(personalCard, 'is-selected', selected === 'personal');
        this.#dependencies.toggleClassName(organizationCard, 'is-selected', selected === 'organization_commercial');
        this.#dependencies.toggleClassName(attestationRegion, 'is-expanded', personalSelected);
        this.#dependencies.updateAttribute(attestationRegion, 'aria-hidden', personalSelected ? 'false' : 'true');
        this.#dependencies.updateAttribute(attestationRegion, 'inert', personalSelected ? null : '');
        this.#dependencies.updateProperty(attestationInput, 'checked', this.#dependencies.state.attestationConfirmed);
        this.#dependencies.updateProperty(attestationInput, 'disabled', !personalSelected);
        if (revealAttestation) scrollElementIntoView(attestationInput, { block: 'center' });
    }

    syncAccountError(account: WizardAccountUi, message: string | null): void {
        if (message !== null) this.#dependencies.updateText(account.errorBox, message);
        this.#dependencies.toggleClassName(account.errorRegion, 'is-expanded', message !== null);
        this.#dependencies.updateAttribute(account.errorRegion, 'aria-hidden', message === null ? 'true' : 'false');
    }

    selectedProductAccessFlow(ui: WizardUi): ProductAccessFlow | null {
        const selected = optionalInput(dom.resolve('input[name="wizard-product-access"]:checked', ui.content), 'Selected product access choice');
        return selected === null ? null : readProductAccessFlow(selected.value);
    }

    syncProductAccessSelection(ui: WizardUi, selected: ProductAccessFlow | null, focusPanel: boolean): void {
        for (const element of dom.resolveAll('input[name="wizard-product-access"]', ui.content)) {
            if (!(element instanceof HTMLInputElement)) throw new TypeError('Wizard product access choice must be an input');
            const flow = readProductAccessFlow(element.value);
            if (flow === null) throw new TypeError('Wizard product access choice is invalid');
            const card = element.closest('.wizard-choice-card');
            if (!(card instanceof HTMLElement)) throw new TypeError('Wizard product access choice card is unavailable');
            this.#dependencies.updateProperty(element, 'checked', flow === selected);
            this.#dependencies.toggleClassName(card, 'is-selected', flow === selected);
        }
        let activePanel: HTMLElement | null = null;
        for (const element of dom.resolveAll('[data-product-access-panel]', ui.content)) {
            if (!(element instanceof HTMLElement)) throw new TypeError('Wizard product access panel must be an element');
            const active = element.dataset['productAccessPanel'] === selected;
            this.#dependencies.toggleHidden(element, !active);
            if (active) activePanel = element;
        }
        const prompt = this.#dependencies.requireHTMLElement('[data-wizard-path-prompt]', ui.content);
        this.#dependencies.toggleHidden(prompt, selected !== null);
        this.#prefillOrganizationCountry(ui, selected);
        this.syncNavigation(ui, 'product_access');
        if (focusPanel && activePanel !== null) {
            activePanel.focus({ preventScroll: true });
            scrollElementIntoView(activePanel);
        }
    }

    #productAccessNavigation(ui: WizardUi, isBusy: boolean, selected: ProductAccessFlow | null): ProductAccessNavigation {
        const operation = this.#dependencies.state.status?.operation ?? null;
        const operationInProgress = operation !== null && isLicensingOperationInProgress(operation.state);
        let navigation: ProductAccessNavigation;
        if (selected === null) {
            navigation = { action: 'wizard-next', disabled: true, label: i18n.t('wizard.productAccess.blocked.choosePath'), reason: i18n.t('wizard.productAccess.blocked.choosePath') };
        } else if (selected === 'evaluation') {
            navigation = this.#evaluationNavigation(ui);
        } else if (selected === 'online_activation') {
            navigation = this.#activationNavigation(ui);
        } else {
            navigation = { action: 'wizard-export-offline', disabled: false, label: i18n.t('wizard.productAccess.offline.export'), reason: '' };
        }
        const authoritativeFlow = this.#dependencies.state.status?.selectedProductAccessFlow ?? null;
        if (isBusy || (operationInProgress && selected === authoritativeFlow)) navigation = { ...navigation, disabled: true, reason: i18n.t('wizard.productAccess.blocked.operationInProgress') };
        this.#syncProductAccessReason(ui, selected, navigation.reason);
        return navigation;
    }

    #evaluationNavigation(ui: WizardUi): ProductAccessNavigation {
        if (this.#dependencies.state.status?.pendingEvaluation !== null) return { action: 'wizard-activate-evaluation', disabled: false, label: i18n.t('wizard.productAccess.evaluation.activate'), reason: '' };
        const form = dom.resolve('#wizard-organization-form', ui.content);
        if (!(form instanceof HTMLFormElement)) return { action: 'wizard-start-evaluation', disabled: true, label: i18n.t('wizard.productAccess.evaluation.action'), reason: i18n.t('wizard.productAccess.blocked.organizationFields') };
        for (const control of Array.from(form.elements)) {
            if (control instanceof HTMLInputElement && control.type !== 'checkbox' && (control.value.trim().length === 0 || !control.checkValidity())) return { action: 'wizard-start-evaluation', disabled: true, label: i18n.t('wizard.productAccess.evaluation.action'), reason: i18n.t('wizard.productAccess.blocked.organizationFields') };
        }
        const acceptance = optionalInput(dom.resolve('#wizard-evaluation-acknowledgement', ui.content), 'Wizard evaluation acceptance');
        if (acceptance?.checked !== true) return { action: 'wizard-start-evaluation', disabled: true, label: i18n.t('wizard.productAccess.evaluation.action'), reason: i18n.t('wizard.productAccess.blocked.evaluationAcceptance') };
        return { action: 'wizard-start-evaluation', disabled: false, label: i18n.t('wizard.productAccess.evaluation.action'), reason: '' };
    }

    #activationNavigation(ui: WizardUi): ProductAccessNavigation {
        const key = this.optionalProductKeyInput(ui);
        if ((key?.value.trim().length ?? 0) < 16) return { action: 'wizard-activate', disabled: true, label: i18n.t('wizard.productAccess.key.action'), reason: i18n.t('wizard.productAccess.blocked.licenseKey') };
        const acceptance = optionalInput(dom.resolve('#wizard-activation-acceptance', ui.content), 'Wizard activation acceptance');
        if (acceptance?.checked !== true) return { action: 'wizard-activate', disabled: true, label: i18n.t('wizard.productAccess.key.action'), reason: '' };
        return { action: 'wizard-activate', disabled: false, label: i18n.t('wizard.productAccess.key.action'), reason: '' };
    }

    #prefillOrganizationCountry(ui: WizardUi, selected: ProductAccessFlow | null): void {
        if (selected !== 'evaluation') return;
        const input = optionalInput(dom.resolve('#wizard-organization-country', ui.content), 'Wizard organization country input');
        if (input === null || input.value.length !== 0) return;
        const countryCode = resolveBrowserCountryCode();
        if (countryCode !== null) input.value = countryCode;
    }

    #syncProductAccessReason(ui: WizardUi, selected: ProductAccessFlow | null, message: string): void {
        for (const element of dom.resolveAll('[data-wizard-action-reason]', ui.content)) {
            if (!(element instanceof HTMLElement)) throw new TypeError('Wizard product access reason must be an element');
            const active = selected !== null && element.closest(`[data-product-access-panel="${selected}"]`) !== null;
            this.#dependencies.updateText(element, active ? message : '');
            this.#dependencies.toggleHidden(element, !active || message.length === 0);
        }
        if (message.length === 0) ui.navNextButton.removeAttribute('aria-describedby');
        else this.#dependencies.updateAttribute(ui.navNextButton, 'aria-describedby', selected === null ? 'wizard-path-prompt' : `wizard-${selected}-action-reason`);
    }

    #isAccountSubmitEligible(): boolean {
        const { form } = this.requireAccountUi();
        return isWizardAccountFormEligibleForSubmit(form);
    }

    #getNextLabel(stepId: WizardStepId, ui: WizardUi): string {
        switch (stepId) {
            case 'welcome':
                return i18n.t('wizard.navigation.getStarted');
            case 'license':
                return i18n.t('wizard.navigation.acceptLicense');
            case 'use':
                return i18n.t('wizard.navigation.continue');
            case 'product_access':
                return i18n.t('wizard.navigation.continue');
            case 'account':
                return getBusyDisabledToken(ui.navNextButton) === null ? i18n.t('wizard.navigation.createAccount') : i18n.t('wizard.userCreation.creating');
            case 'complete':
                if (this.#dependencies.state.isSessionActivationRequired) return i18n.t('wizard.navigation.signIn');
                if (this.#dependencies.aiSetup.hasReadyModel()) return i18n.t('wizard.aiSetup.nav.startChatting');
                return this.#dependencies.state.isAiSetupResume ? i18n.t('wizard.aiSetup.nav.close') : i18n.t('wizard.navigation.enterSoai');
            case 'ai_sources':
            case 'ai_connect':
            case 'ai_models':
            case 'ai_progress':
                return this.#dependencies.aiSetup.nextLabel(stepId);
        }
    }
}

export { WizardPageUiController };
export type { WizardAiSetupNavigation };
