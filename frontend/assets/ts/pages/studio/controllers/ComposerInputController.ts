/* SoAI - Studio composer field input handling [frontend/assets/ts/pages/studio/controllers/ComposerInputController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { composeTextareaInsertion } from '@core/dom/textareaInsertion.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { isPresenceExiting } from '@core/animations/presence/public.ts';
import { syncAttributeValue } from '@core/dom/patching.ts';
import { expandStudioDisclosure, collapseStudioDisclosure, syncStudioHint, syncStudioOutputPresentation, updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { dom } from '@core/dom/dom.ts';
import { i18n } from '@core/i18n/index.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { sizingFor } from '@pages/studio/contracts/sessionDomain.ts';
import { renderTranslateGroup, type StudioTranslationChoices } from '@pages/studio/rendering/composerPromptFieldWidget.ts';
import { BUILT_IN_UPSCALER, outputMaximum, outputSize, outputWarning, renderOutputWarning, renderCountCustom, renderCustomSize, renderOutputEditor, renderOutputInputs, renderUpscalerPicker, sizeFieldError, wantsUpscaler } from '@pages/studio/rendering/composerSizeFieldsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { reconcileEditOutput, reconcileSize, reconcileUpscale } from '@pages/studio/state/reconcileState.ts';
import { currentOperationSize, currentSize, outputPlan, smallerOriginalTarget } from '@pages/studio/state/selectorsDomain.ts';
import { countError, outputError, STUDIO_DIGITS, validateCustomSize } from '@pages/studio/state/validationDomain.ts';
import { countForSliderPosition, sliderPositionForCount } from '@pages/studio/mappers/countSliderScaleDomain.ts';
import { aspectLockedSize, sizeChoices } from '@pages/studio/mappers/geometryDomain.ts';
import type { ComposerFieldsController } from '@pages/studio/controllers/ComposerFieldsController.ts';

interface ComposerInputHooks {
    readonly fields: ComposerFieldsController;
    translation(): StudioTranslationChoices;
    renderBar(): void;
}

const readDigits = (value: string): number => (STUDIO_DIGITS.test(value.trim()) ? Number(value.trim()) : Number.NaN);

const syncCountRange = (range: HTMLInputElement, count: number): void => {
    range.value = String(sliderPositionForCount(count));
    syncAttributeValue(range, 'aria-valuetext', i18n.formatNumber(count));
};

class ComposerInputController {
    readonly #host: StudioPageHost;
    readonly #hooks: ComposerInputHooks;

    constructor(host: StudioPageHost, hooks: ComposerInputHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    #ref(name: string): HTMLElement | null {
        return studioRef(this.#host.ui.fields, name);
    }

    #setError(name: string, message: string | null, inputs: readonly Element[]): void {
        syncStudioHint(this.#ref(name), message ?? '');
        for (const input of inputs) if (input instanceof HTMLElement) syncAttributeValue(input, 'aria-invalid', String(message !== null));
    }

    insertSavedPrompt(content: string): void {
        const host = this.#host;
        if (!host.isCurrent()) return;
        const prompt = optionalStudioChild(host.ui.fields, '#studio-prompt', HTMLTextAreaElement);
        if (prompt === null) return;
        const insertion = composeTextareaInsertion(prompt, content, 'block');
        if (insertion.value.length > prompt.maxLength) host.feedback.warning(i18n.t('studio.errors.prompt.action'));
        else {
            prompt.value = insertion.value;
            prompt.setSelectionRange(insertion.caret, insertion.caret);
            this.handleInput(prompt);
        }
        host.setTimer(() => {
            if (host.isCurrent() && prompt.isConnected) prompt.focus({ preventScroll: true });
        }, 0);
    }

    handleInput(target: HTMLElement): boolean {
        const { state } = this.#host;
        if (target instanceof HTMLTextAreaElement && target.id === 'studio-prompt') {
            state.draft.prompt = target.value;
            this.#hooks.fields.syncPromptMeta();
        } else if (target instanceof HTMLInputElement && target.dataset['custom'] !== undefined) {
            const value = readDigits(target.value);
            sizingFor(state.draft, state.mode).custom = target.dataset['custom'] === 'width' ? { ...sizingFor(state.draft, state.mode).custom, width: value } : { ...sizingFor(state.draft, state.mode).custom, height: value };
            this.#syncCustomSize();
        } else if (target instanceof HTMLInputElement && target.dataset['output'] !== undefined) {
            this.#updateOutputSide(target.dataset['output'] === 'height' ? 'height' : 'width', readDigits(target.value));
        } else if (target instanceof HTMLInputElement && (target.id === 'studio-count-custom' || target.id === 'studio-count-range')) {
            const fromRange = target.id === 'studio-count-range';
            state.draft.count = fromRange ? countForSliderPosition(target.valueAsNumber) : target.valueAsNumber;
            const error = countError(state);
            const number = optionalStudioChild(this.#host.ui.fields, '#studio-count-custom', HTMLInputElement);
            const range = optionalStudioChild(this.#host.ui.fields, '#studio-count-range', HTMLInputElement);
            if (error === null) {
                if (range !== null) syncCountRange(range, state.draft.count);
                if (fromRange && number !== null) number.value = String(state.draft.count);
            }
            this.#setError('count-custom-error', error, number === null ? [] : [number]);
        } else return false;
        state.draftSequence.invalidate();
        this.#hooks.renderBar();
        return true;
    }

    #syncCustomSize(): void {
        const inputs = dom.resolveAll('[data-custom]', this.#host.ui.fields);
        this.#setError('custom-error', validateCustomSize(this.#host.state), inputs);
        this.#syncOutput();
    }

    #updateOutputSide(side: 'width' | 'height', value: number): void {
        const { state } = this.#host;
        const plan = outputPlan(state);
        const reference = state.mode === 'upscale' ? state.draft.upscale.source : (plan?.editReference ?? null);
        const current = outputSize(state);
        if (reference === null || current === null) return;
        const valid = Number.isSafeInteger(value) && value >= 1;
        const changedSide = side === 'width' ? { width: value } : { height: value };
        const next = valid ? aspectLockedSize(reference, changedSide) : { ...current, ...changedSide };
        if (state.mode === 'upscale') state.draft.upscale.target = next;
        else if (plan !== null) sizingFor(state.draft, state.mode).output = { mode: 'custom', ...next, aspect: state.mode === 'edit' ? 'original' : 'native' };
        this.#syncOutput();
    }

    #syncOutputInputs(): void {
        const fields = this.#host.ui.fields;
        const size = outputSize(this.#host.state);
        const maximum = outputMaximum(this.#host.state);
        const sides: readonly (readonly [string, number | undefined, number | undefined])[] = [
            ['#studio-output-w', size?.width, maximum?.width],
            ['#studio-output-h', size?.height, maximum?.height]
        ];
        for (const [selector, value, limit] of sides) {
            const input = optionalStudioChild(fields, selector, HTMLInputElement);
            if (input === null || value === undefined) continue;
            if (input !== this.#host.documentRef.activeElement && Number.isInteger(value) && input.value !== String(value)) input.value = String(value);
            syncAttributeValue(input, 'max', limit === undefined ? null : String(limit));
        }
    }

    #syncUpscalerPicker(): void {
        const { state } = this.#host;
        const host = this.#ref('upscaler-host');
        if (state.mode === 'upscale' || !wantsUpscaler(state)) {
            collapseStudioDisclosure(host);
            return;
        }
        const markup = renderUpscalerPicker(state);
        const existing = host?.firstElementChild;
        const shown = expandStudioDisclosure(host, markup);
        if (shown === null || shown !== existing) return;
        const control = optionalStudioChild(shown, '#studio-upscaler', HTMLSelectElement);
        if (control === null) return;
        const next = requireSingleRootElement({ documentRef: this.#host.documentRef, html: markup });
        const fresh = optionalStudioChild(next, '#studio-upscaler', HTMLSelectElement);
        if (fresh !== null) reconcileChildNodes(control, Array.from(fresh.childNodes));
        const value = sizingFor(state.draft, state.mode).upscalerId ?? BUILT_IN_UPSCALER;
        if (control.value !== value) control.value = value;
    }

    #syncOutput(): void {
        const { state } = this.#host;
        this.#hooks.fields.invalidate(state.mode === 'upscale' ? 'factor' : 'size');
        syncStudioOutputPresentation(this.#host.ui.fields, state);
        this.#syncOutputInputs();
        this.#setError('output-error', outputError(state), dom.resolveAll('[data-output]', this.#host.ui.fields));
        this.#syncUpscalerPicker();
        this.#syncOutputWarning();
    }

    #syncOutputWarning(): void {
        const { state } = this.#host;
        const host = this.#ref('output-warning-host');
        const text = state.mode === 'upscale' ? null : outputWarning(state);
        if (text === null) {
            collapseStudioDisclosure(host);
            return;
        }
        const existing = host?.firstElementChild;
        const shown = existing instanceof HTMLElement && !isPresenceExiting(existing) ? existing : expandStudioDisclosure(host, renderOutputWarning(state));
        updateStudioDisclosureText(shown, text);
    }

    toggleResolution(): void {
        const { state } = this.#host;
        state.draft.outputOpen = !state.draft.outputOpen;
        const toggle = this.#ref('output-toggle');
        if (toggle !== null) {
            const label = state.draft.outputOpen ? i18n.t('studio.output.closeEditor') : i18n.t('studio.output.openEditor');
            toggle.setAttribute('aria-expanded', String(state.draft.outputOpen));
            toggle.setAttribute('aria-label', label);
            setTooltipText(toggle, label);
        }
        this.#hooks.fields.invalidate(state.mode === 'upscale' ? 'factor' : 'size');
        if (state.draft.outputOpen) expandStudioDisclosure(this.#ref('output-host'), renderOutputEditor(state));
        else collapseStudioDisclosure(this.#ref('output-host'));
    }

    #selectOutput(value: string): void {
        const { state } = this.#host;
        const plan = outputPlan(state);
        const sizing = sizingFor(state.draft, state.mode);
        const initial = plan === null ? currentSize(state) : (smallerOriginalTarget(state, plan) ?? plan.output);
        if (value === 'custom' && (sizing.output.mode === 'custom' || initial === null)) return;
        sizing.output = value === 'custom' && initial !== null ? { mode: 'custom', width: initial.width, height: initial.height, aspect: state.mode === 'edit' ? 'original' : 'native' } : value === 'original' ? { mode: 'original' } : { mode: 'native' };
        if (state.mode === 'edit') reconcileEditOutput(state);
        if (sizing.output.mode === 'custom') expandStudioDisclosure(this.#ref('output-custom-host'), renderOutputInputs(state));
        else collapseStudioDisclosure(this.#ref('output-custom-host'));
        this.#syncOutput();
    }

    handleChange(target: HTMLElement): boolean {
        const { state } = this.#host;
        if (target instanceof HTMLInputElement && target.id === 'studio-translate') {
            state.draft.translate = target.checked;
            if (target.checked) expandStudioDisclosure(this.#ref('translate-host'), renderTranslateGroup(state, this.#hooks.translation()));
            else collapseStudioDisclosure(this.#ref('translate-host'));
        } else if (target instanceof HTMLSelectElement && target.id === 'studio-translate-model') {
            state.draft.translateModel = target.value;
        } else if (target instanceof HTMLSelectElement && target.id === 'studio-model') {
            this.selectModel(target.value);
            return true;
        } else if (target instanceof HTMLSelectElement && target.id === 'studio-upscaler') {
            sizingFor(state.draft, state.mode).upscalerId = target.value === BUILT_IN_UPSCALER ? null : target.value;
            this.#syncOutput();
        } else return false;
        state.draftSequence.invalidate();
        this.#hooks.renderBar();
        return true;
    }

    selectModel(id: string): void {
        const { state } = this.#host;
        if (state.mode === 'upscale') {
            if (state.draft.upscale.modelId === id) return;
            state.draft.upscale.modelId = id;
            state.draft.upscale.chosen = true;
            reconcileUpscale(state);
            if (state.draft.upscale.target !== null && outputError(state) !== null) state.draft.upscale.target = null;
        } else {
            if (state.draft.modelId === id) return;
            state.draft.modelId = id;
            state.draft.rememberedModelId = null;
            reconcileSize(state, { chooseUsableSize: true });
        }
        state.intakeSequence.invalidate();
        state.draftSequence.invalidate();
        this.#hooks.fields.refreshModelDependentFields(true);
    }

    selectChoice(group: 'size' | 'count' | 'factor' | 'output', value: string): boolean {
        const { state } = this.#host;
        state.draftSequence.invalidate();
        if (group === 'factor') {
            state.draft.upscale.factor = Number(value);
            state.draft.upscale.target = null;
            this.#syncChips(group, value);
            this.#syncOutput();
            this.#hooks.renderBar();
            return true;
        }
        this.#syncChips(group, value);
        if (group === 'count') this.#selectCount(value);
        else if (group === 'output') this.#selectOutput(value);
        else this.#selectSize(value);
        if (group === 'count') this.#hooks.fields.invalidate(group);
        this.#hooks.renderBar();
        return true;
    }

    #syncChips(group: 'size' | 'count' | 'factor' | 'output', value: string): void {
        const container = optionalStudioChild(this.#host.ui.fields, `[data-choice-group="studio-${group}-label"]`, HTMLElement);
        if (container === null) return;
        for (const chip of Array.from(container.children)) {
            if (!(chip instanceof HTMLButtonElement)) continue;
            const checked = chip.dataset['choiceValue'] === value;
            chip.setAttribute('aria-checked', String(checked));
            chip.tabIndex = checked ? 0 : -1;
            chip.classList.toggle('is-selected', checked);
        }
    }

    #selectSize(value: string): void {
        const { state } = this.#host;
        const wasCustom = sizingFor(state.draft, state.mode).sizeKey === 'custom';
        sizingFor(state.draft, state.mode).sizeKey = value === 'automatic' ? null : value;
        const size = currentOperationSize(state);
        if (value === 'custom' && !wasCustom && size?.type === 'grid') {
            const first = sizeChoices(size)[0];
            if (!Number.isInteger(sizingFor(state.draft, state.mode).custom.width) && first !== undefined) sizingFor(state.draft, state.mode).custom = { width: first.width, height: first.height };
            expandStudioDisclosure(this.#ref('custom-host'), renderCustomSize(state, size));
        } else if (value !== 'custom' && wasCustom) collapseStudioDisclosure(this.#ref('custom-host'));
        this.#syncOutput();
        this.#setError('size-error', sizeFieldError(state), []);
    }

    #selectCount(value: string): void {
        const { state } = this.#host;
        const wasCustom = state.draft.countCustom;
        state.draft.countCustom = value === 'custom';
        if (value !== 'custom') state.draft.count = Number(value);
        if (state.draft.countCustom && !wasCustom) {
            const shown = expandStudioDisclosure(this.#ref('count-custom-host'), renderCountCustom(state));
            if (shown !== null) {
                const number = optionalStudioChild(shown, '#studio-count-custom', HTMLInputElement);
                const range = optionalStudioChild(shown, '#studio-count-range', HTMLInputElement);
                const error = countError(state);
                if (number !== null) number.value = Number.isFinite(state.draft.count) ? String(state.draft.count) : '';
                if (range !== null) syncCountRange(range, error === null ? state.draft.count : 1);
                this.#setError('count-custom-error', error, number === null ? [] : [number]);
            }
        } else if (!state.draft.countCustom && wasCustom) collapseStudioDisclosure(this.#ref('count-custom-host'));
    }

    swapSize(): void {
        const { state } = this.#host;
        state.draftSequence.invalidate();
        sizingFor(state.draft, state.mode).custom = { width: sizingFor(state.draft, state.mode).custom.height, height: sizingFor(state.draft, state.mode).custom.width };
        const fields = this.#host.ui.fields;
        const width = optionalStudioChild(fields, '#studio-custom-w', HTMLInputElement);
        const height = optionalStudioChild(fields, '#studio-custom-h', HTMLInputElement);
        if (width !== null) width.value = String(sizingFor(state.draft, state.mode).custom.width);
        if (height !== null) height.value = String(sizingFor(state.draft, state.mode).custom.height);
        this.#syncCustomSize();
        this.#hooks.renderBar();
    }
}

export { ComposerInputController };
