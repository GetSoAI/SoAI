/* SoAI - Studio advanced generation settings [frontend/assets/ts/pages/studio/controllers/ComposerAdvancedController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { isStudioNoisePercent, STUDIO_DEFAULT_NOISE_PERCENT } from '@core/studio/noise.ts';
import { isStudioSeedMode, STUDIO_DEFAULT_SEED_MODE } from '@core/studio/seedModes.ts';
import { isPresenceExiting, setPresenceHidden } from '@core/animations/presence/public.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { i18n } from '@core/i18n/index.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { formatNoisePercent, patchRetainedAdvancedNoise, renderAdvancedBody, renderSeedInput, resetButton, seedHelp } from '@pages/studio/rendering/composerAdvancedFieldWidget.ts';
import { morphStudioElements, expandStudioDisclosure, collapseStudioDisclosure, syncStudioHint, updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { optionalStudioChild, requireStudioChild, studioRef } from '@pages/studio/dom.ts';
import { changedSettings, seedTakesValue, selectedOperation, tunableParameterSpec } from '@pages/studio/state/selectorsDomain.ts';
import { parameterInvalid, validateSeed } from '@pages/studio/state/validationDomain.ts';

interface ComposerAdvancedHooks {
    renderBar(): void;
}

const DECIMAL = /^-?\d+(?:\.\d+)?$/;
const RANDOM_SEED_SPAN = 2 ** 31;

class ComposerAdvancedController {
    readonly #host: StudioPageHost;
    readonly #hooks: ComposerAdvancedHooks;

    constructor(host: StudioPageHost, hooks: ComposerAdvancedHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    #ref(name: string): HTMLElement | null {
        return studioRef(this.#host.ui.fields, name);
    }

    handleInput(target: HTMLElement): boolean {
        const { state } = this.#host;
        if (target instanceof HTMLInputElement && target.id === 'studio-noise') {
            if (target.disabled || !state.advancedOpen || target.closest('[inert]') !== null) return false;
            const value = target.valueAsNumber;
            const previous = state.draft.noisePercent;
            if (!isStudioNoisePercent(value) || value === previous) return true;
            state.draft.noisePercent = value;
            state.draftSequence.invalidate();
            const display = formatNoisePercent(value);
            const readout = requireStudioChild(this.#host.ui.fields, '[data-studio-ref="noise-value"]', HTMLElement);
            syncAttributeValue(target, 'aria-valuetext', display);
            syncTextContent(readout, display);
            if ((previous === STUDIO_DEFAULT_NOISE_PERCENT) !== (value === STUDIO_DEFAULT_NOISE_PERCENT)) {
                this.#syncChanges();
                this.#hooks.renderBar();
            }
            return true;
        }
        if (target instanceof HTMLInputElement && target.dataset['parameter'] !== undefined) {
            const role = target.dataset['parameter'];
            const text = target.value.trim();
            const value = DECIMAL.test(text) ? Number(text) : Number.NaN;
            const spec = tunableParameterSpec(state, role);
            if (spec === null) return false;
            if (value === spec.defaultValue || (!spec.hasDefault && text === '' && !target.validity.badInput)) delete state.draft.overrides[role];
            else state.draft.overrides[role] = value;
            target.setAttribute('aria-invalid', String(parameterInvalid(state, role, Number.isNaN(value) ? null : value)));
            this.#syncChanges();
        } else if (target instanceof HTMLTextAreaElement && target.id === 'studio-negative') {
            state.draft.negative = target.value;
            this.#syncChanges();
        } else if (target instanceof HTMLInputElement && target.id === 'studio-seed') {
            const seed = target.value.trim();
            if (state.draft.seed !== seed) state.seedSequence.invalidate();
            state.draft.seed = seed;
            const message = validateSeed(state);
            syncStudioHint(this.#ref('seed-error'), message ?? '');
            target.setAttribute('aria-invalid', String(message !== null));
        } else return false;
        state.draftSequence.invalidate();
        this.#hooks.renderBar();
        return true;
    }

    handleChange(target: HTMLElement): boolean {
        if (!(target instanceof HTMLSelectElement) || target.id !== 'studio-seed-mode') return false;
        this.#selectSeedMode(target.value);
        this.#hooks.renderBar();
        return true;
    }

    #selectSeedMode(value: string): void {
        const { state } = this.#host;
        const mode = isStudioSeedMode(value) ? value : STUDIO_DEFAULT_SEED_MODE;
        state.draftSequence.invalidate();
        if (state.draft.seedMode !== mode) state.seedSequence.invalidate();
        state.draft.seedMode = mode;
        if (seedTakesValue(mode) && state.draft.seed.trim() === '') state.draft.seed = String(Math.floor(Math.random() * RANDOM_SEED_SPAN));
        if (seedTakesValue(mode)) expandStudioDisclosure(this.#ref('seed-host'), renderSeedInput(state));
        else collapseStudioDisclosure(this.#ref('seed-host'));
        updateStudioDisclosureText(this.#ref('seed-help'), seedHelp(mode));
        this.#syncChanges();
    }

    toggle(): void {
        const { state } = this.#host;
        if (selectedOperation(state) === null) return;
        state.advancedOpen = !state.advancedOpen;
        optionalStudioChild(this.#host.ui.fields, '[data-field="advanced"] .studio-advanced-toggle', HTMLElement)?.setAttribute('aria-expanded', String(state.advancedOpen));
        if (state.advancedOpen) expandStudioDisclosure(this.#ref('advanced-host'), renderAdvancedBody(state), patchRetainedAdvancedNoise)?.scrollIntoView({ block: 'nearest', behavior: isReducedAnimationScope(this.#host.ui.fields) ? 'auto' : 'smooth' });
        else collapseStudioDisclosure(this.#ref('advanced-host'));
    }

    reset(): void {
        const { state } = this.#host;
        state.draftSequence.invalidate();
        state.draft.overrides = {};
        state.draft.negative = '';
        state.draft.noisePercent = STUDIO_DEFAULT_NOISE_PERCENT;
        state.seedSequence.invalidate();
        state.draft.seedMode = STUDIO_DEFAULT_SEED_MODE;
        const body = this.#ref('advanced-host')?.firstElementChild;
        if (body instanceof HTMLElement) {
            const next = requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderAdvancedBody(state) });
            morphStudioElements([[body, () => body.replaceChildren(...Array.from(next.childNodes))]]);
        }
        this.#syncChanges();
        this.#hooks.renderBar();
    }

    #syncChanges(): void {
        const changed = changedSettings(this.#host.state);
        const count = changed.size;
        for (const dot of dom.resolveAll('[data-changed-setting]', this.#host.ui.fields)) if (dot instanceof HTMLElement) setPresenceHidden(dot, !changed.has(dot.dataset['changedSetting'] ?? ''));
        syncStudioHint(this.#ref('advanced-count'), count === 0 ? '' : i18n.plural('studio.advanced.changedCount', count));
        const resetHost = this.#ref('reset-host');
        const shown = resetHost?.firstElementChild;
        const visible = shown instanceof HTMLElement && !isPresenceExiting(shown);
        if (count > 0 && !visible) expandStudioDisclosure(resetHost, resetButton());
        else if (count === 0 && visible) collapseStudioDisclosure(resetHost);
    }
}

export { ComposerAdvancedController };
