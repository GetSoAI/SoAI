/* SoAI - Studio composer field rendering and mode transitions [frontend/assets/ts/pages/studio/controllers/ComposerFieldsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle, insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { dom } from '@core/dom/dom.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { syncSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioDraft, StudioMode } from '@pages/studio/contracts/sessionDomain.ts';
import { CountChoicesController } from '@pages/studio/controllers/CountChoicesController.ts';
import { patchAdvancedField, renderAdvancedField } from '@pages/studio/rendering/composerAdvancedFieldWidget.ts';
import { patchStudioImageField, renderReferencesField, renderSourceField } from '@pages/studio/rendering/composerImageFieldsWidget.ts';
import { renderModelField } from '@pages/studio/rendering/composerModelFieldWidget.ts';
import { promptCounterText, promptPlaceholder, promptTokenHelp, renderPromptField, renderTranslateDisclosure, renderTranslateToggle, type StudioTranslationChoices } from '@pages/studio/rendering/composerPromptFieldWidget.ts';
import { renderCountField, renderFactorField, renderSizeField } from '@pages/studio/rendering/composerSizeFieldsWidget.ts';
import { animateStudioOutputValue, collapseStudioDisclosure, morphStudioElements, syncStudioHint, updateStudioDisclosureText, type StudioMorphEntry } from '@pages/studio/rendering/composerElementsWidget.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { loadingRow } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { renderSetupNotice } from '@pages/studio/rendering/placeholderWidget.ts';
import { commitAfterStudioExit } from '@pages/studio/services/exitMotionDomain.ts';
import { changeStudioMode } from '@pages/studio/state/studioSession.ts';
import { reconcileEditOutput, reconcileModel } from '@pages/studio/state/reconcileState.ts';
import { selectedOperation } from '@pages/studio/state/selectorsDomain.ts';
import { modeTitle } from '@pages/studio/view.ts';
import { i18n } from '@core/i18n/index.ts';
import { rememberStudioMode } from '@pages/studio/state/preferencesState.ts';

type StudioFieldRenderer = readonly [string, () => TrustedHtml];

interface ComposerFieldsHooks {
    translation(): StudioTranslationChoices;
    renderBar(): void;
    renderResultsPlaceholder(): void;
}

const SCROLL_BACK_MARGIN = 24;

class ComposerFieldsController {
    readonly #host: StudioPageHost;
    readonly #hooks: ComposerFieldsHooks;
    readonly #markup = new Map<string, string>();
    readonly #countChoices: CountChoicesController;
    #renderedDraft: StudioDraft | null = null;
    #renderRevision = 0;
    #switching = false;

    constructor(host: StudioPageHost, hooks: ComposerFieldsHooks) {
        this.#host = host;
        this.#hooks = hooks;
        this.#countChoices = new CountChoicesController(host);
    }

    get switching(): boolean {
        return this.#switching;
    }

    #composerFields(): readonly StudioFieldRenderer[] {
        const state = this.#host.state;
        const advanced: StudioFieldRenderer = ['advanced', () => renderAdvancedField(state)];
        if (state.mode === 'upscale') return [['source', () => renderSourceField(state)], ['factor', () => renderFactorField(state)], advanced];
        return [...(this.#withReferences() ? [['references', () => renderReferencesField(state)] satisfies StudioFieldRenderer] : []), ['prompt', () => renderPromptField(state, this.#hooks.translation())], ['size', () => renderSizeField(state)], ['count', () => renderCountField(state)], advanced];
    }

    #withReferences(): boolean {
        const state = this.#host.state;
        return state.mode !== 'upscale' && (state.mode === 'edit' || state.draft.references.length > 0);
    }

    renderLoading(): void {
        dom.setHTML(this.#host.ui.fields, loadingRow(i18n.t('studio.setup.loading'), 'studio-loading'));
        this.#countChoices.sync();
    }

    renderFields(animate = false): void {
        const { state, ui } = this.#host;
        const fields = ui.fields;
        const composer = studioRef(fields, 'composer-host');
        this.#renderedDraft = state.draft;
        syncAttributeValue(fields, 'data-mode', state.mode);
        if (composer === null) {
            const model = renderModelField(state);
            dom.setHTML(fields, uiHtml`${model}<div class="studio-disclosure-host studio-composer-host" data-studio-ref="composer-host"></div>`);
            this.#markup.set('model', model.html);
        } else {
            this.#syncModel();
            composer.replaceChildren();
        }
        this.#syncComposer(animate);
        this.#countChoices.sync();
        this.refreshSetupNotice(animate);
        this.syncPromptMeta();
    }

    #swap(name: string, markup: TrustedHtml, animate: boolean): StudioMorphEntry | null {
        const node = optionalStudioChild(this.#host.ui.fields, `[data-field="${name}"]:not([data-presence-state="exiting"])`, HTMLElement);
        if (node === null || this.#markup.get(name) === markup.html) return null;
        this.#markup.set(name, markup.html);
        const next = requireSingleRootElement({ documentRef: this.#host.documentRef, html: markup });
        if (name === 'references' || name === 'source') {
            patchStudioImageField(this.#host, node, next, animate);
            return null;
        }
        if (name === 'advanced') return [node, () => patchAdvancedField(node, next)];
        const outputValue = studioRef(node, 'output-value');
        const nextOutputValue = studioRef(next, 'output-value');
        const help = studioRef(node, `${name}-help`);
        const nextHelp = studioRef(next, `${name}-help`);
        const commit = (): void => {
            if (outputValue !== null) nextOutputValue?.replaceWith(outputValue);
            const retainsHelp = help !== null && nextHelp !== null && !help.hidden && !nextHelp.hidden;
            if (retainsHelp) nextHelp.replaceWith(help);
            node.replaceChildren(...next.childNodes);
            if (outputValue !== null && nextOutputValue !== null) animateStudioOutputValue(outputValue, nextOutputValue, animate);
            if (retainsHelp) updateStudioDisclosureText(help, nextHelp.textContent, animate);
        };
        const leaving = nextOutputValue === null ? outputValue?.parentElement : null;
        if (leaving == null) {
            commitAfterStudioExit(this.#host, node, [], () => undefined);
            return [node, commit];
        }
        commitAfterStudioExit(this.#host, node, animate ? [leaving] : [], () => morphStudioElements([[node, commit]], animate));
        return null;
    }

    #syncModel(): void {
        const { state, ui, documentRef } = this.#host;
        const markup = renderModelField(state);
        const field = optionalStudioChild(ui.fields, '[data-field="model"]', HTMLElement);
        if (field === null || this.#markup.get('model') === markup.html) return;
        this.#markup.set('model', markup.html);
        const next = requireSingleRootElement({ documentRef: documentRef, html: markup });
        const value = optionalStudioChild(next, '#studio-model', HTMLSelectElement)?.value;
        reconcileChildNodes(field, Array.from(next.childNodes));
        const select = optionalStudioChild(field, '#studio-model', HTMLSelectElement);
        if (select !== null && value !== undefined && select.value !== value) select.value = value;
    }

    #syncPrompt(composer: HTMLElement): void {
        const { prompt } = this.#host.state.draft;
        const input = optionalStudioChild(composer, '#studio-prompt', HTMLTextAreaElement);
        if (input !== null && input.value !== prompt) input.value = prompt;
    }

    #syncComposer(animate: boolean): boolean {
        const { state, ui } = this.#host;
        const host = studioRef(ui.fields, 'composer-host');
        if (host === null) return false;
        const current = host.firstElementChild;
        if (selectedOperation(state) === null) {
            if (!(current instanceof HTMLElement) || isPresenceExiting(current)) return false;
            state.advancedOpen = false;
            if (current.contains(this.#host.documentRef.activeElement)) optionalStudioChild(ui.fields, '#studio-model', HTMLSelectElement)?.focus({ preventScroll: true });
            removeWithPresence(current);
            return true;
        }
        if (current instanceof HTMLElement) {
            if (isPresenceExiting(current)) this.#markup.delete('advanced');
            insertWithPresence(host, current, null, animate);
            return false;
        }
        const content = this.#composerFields().map(([name, render]) => {
            const markup = render();
            this.#markup.set(name, markup.html);
            return markup;
        });
        const composer = requireSingleRootElement({ documentRef: this.#host.documentRef, html: uiHtml`<div class="studio-composer" data-studio-ref="composer-content" data-presence data-presence-control>${joinUiHtml(content)}</div>` });
        this.#syncPrompt(composer);
        insertWithPresence(host, composer, null, animate);
        return true;
    }

    refreshModelDependentFields(animate: boolean): void {
        const { state, ui } = this.#host;
        if (state.mode === 'edit') reconcileEditOutput(state);
        this.#syncModel();
        if (this.#switching) return;
        syncAttributeValue(ui.fields, 'data-mode', state.mode);
        const toggled = this.#syncComposer(animate);
        this.#syncReferencesPresence(animate);
        const swaps: (StudioMorphEntry | null)[] = [];
        if (!toggled && selectedOperation(state) !== null) {
            for (const [name, render] of this.#composerFields()) if (name !== 'prompt') swaps.push(this.#swap(name, render(), animate));
        }
        morphStudioElements(
            swaps.filter((entry): entry is StudioMorphEntry => entry !== null),
            animate
        );
        this.#countChoices.sync();
        this.refreshSetupNotice(animate);
        const prompt = optionalStudioChild(ui.fields, '#studio-prompt', HTMLTextAreaElement);
        if (prompt !== null && prompt.placeholder !== promptPlaceholder(state)) prompt.placeholder = promptPlaceholder(state);
        this.syncPromptMeta();
        this.#hooks.renderBar();
    }

    refreshSetupNotice(animate: boolean): void {
        const fields = this.#host.ui.fields;
        const notice = renderSetupNotice(this.#host.state);
        const current = dom.resolveAll(':scope > .studio-setup-notice', fields).filter((node): node is HTMLElement => node instanceof HTMLElement);
        const retained = notice === null ? undefined : current.find((node) => node.dataset['presenceKey'] === notice.key);
        for (const node of current) if (node !== retained && !isPresenceExiting(node)) removeWithPresence(node);
        if (notice === null) return;
        const before = studioRef(fields, 'composer-host');
        insertWithPresence(fields, retained ?? requireSingleRootElement({ documentRef: this.#host.documentRef, html: notice.markup }), before, animate);
    }

    #syncReferencesPresence(animate: boolean): void {
        const composer = studioRef(this.#host.ui.fields, 'composer-content');
        if (composer === null || selectedOperation(this.#host.state) === null) return;
        const existing = optionalStudioChild(composer, ':scope > [data-field="references"]', HTMLElement);
        if (this.#withReferences()) {
            if (existing !== null) {
                insertWithPresence(composer, existing, null, animate);
                return;
            }
            const markup = renderReferencesField(this.#host.state);
            this.#markup.set('references', markup.html);
            insertWithPresence(composer, requireSingleRootElement({ documentRef: this.#host.documentRef, html: markup }), composer.firstElementChild, animate);
        } else if (existing !== null && !isPresenceExiting(existing)) {
            this.#markup.delete('references');
            removeWithPresence(existing);
        }
    }

    showDraft(after?: () => void): void {
        this.#host.state.advancedOpen = false;
        this.syncModeSwitch();
        this.rerenderAll(after);
    }

    refreshTranslation(): void {
        const { state, documentRef } = this.#host;
        const field = optionalStudioChild(this.#host.ui.fields, '[data-field="prompt"]', HTMLElement);
        const actions = field === null ? null : optionalStudioChild(field, '.studio-prompt-actions', HTMLElement);
        const disclosure = field === null ? null : studioRef(field, 'translate-host');
        if (actions === null || disclosure === null) return;
        const translation = this.#hooks.translation();
        const toggle = optionalStudioChild(actions, ':scope > .studio-translate-toggle:not([data-presence-state="exiting"])', HTMLElement);
        const offered = Array.from(optionalStudioChild(disclosure, '#studio-translate-model', HTMLSelectElement)?.options ?? [], (option) => option.value);
        const toggleMarkup = renderTranslateToggle(state, translation);
        if ((toggle !== null) !== (toggleMarkup.html !== '')) {
            if (toggle !== null) removeWithPresence(toggle);
            if (toggleMarkup.html !== '') insertWithPresence(actions, requireSingleRootElement({ documentRef, html: toggleMarkup }), actions.firstChild);
        }
        const disclosureMarkup = renderTranslateDisclosure(state, translation);
        if (disclosureMarkup.html === '' && disclosure.childElementCount > 0) collapseStudioDisclosure(disclosure);
        else if (disclosureMarkup.html !== '' && offered.join('\n') !== translation.models.map((model) => model.id).join('\n')) disclosure.replaceChildren(requireSingleRootElement({ documentRef: documentRef, html: disclosureMarkup }));
    }

    invalidate(name: string): void {
        this.#markup.delete(name);
    }

    syncPromptMeta(): void {
        const fields = this.#host.ui.fields;
        const counter = studioRef(fields, 'prompt-counter');
        const help = studioRef(fields, 'prompt-help');
        if (counter === null || help === null) return;
        const counterText = promptCounterText(this.#host.state);
        syncTextContent(counter, counterText);
        syncStudioHint(help, promptTokenHelp(this.#host.state));
    }

    syncModeSwitch(): void {
        const { state, ui } = this.#host;
        rememberStudioMode(this.#host.storage, state.preferences, state.mode);
        const control = optionalStudioChild(ui.section, '[data-segmented="mode"]', HTMLElement);
        if (control !== null) syncSegmentedControl(control, state.mode);
        syncAttributeValue(ui.fields, 'aria-labelledby', `studio-mode-${state.mode}`);
        syncTextContent(ui.composerTitle, modeTitle(state.mode));
        this.#hooks.renderResultsPlaceholder();
    }

    setMode(mode: StudioMode, focus = false, after?: () => void): void {
        const state = this.#host.state;
        if (state.mode === mode) return;
        const crossesUpscale = (state.mode === 'upscale') !== (mode === 'upscale');
        if (crossesUpscale && state.mode !== 'upscale' && !this.#switching) {
            const prompt = optionalStudioChild(this.#host.ui.fields, '#studio-prompt', HTMLTextAreaElement);
            if (prompt !== null) state.draft.prompt = prompt.value;
        }
        changeStudioMode(state, mode);
        reconcileModel(state);
        this.syncModeSwitch();
        if (focus) optionalStudioChild(this.#host.ui.section, `#studio-mode-${mode}`, HTMLElement)?.focus();
        if (crossesUpscale || this.#switching) {
            state.advancedOpen = false;
            this.#markup.delete('advanced');
            this.rerenderAll(after);
            return;
        }
        this.#scrollToModelIfHidden();
        this.refreshModelDependentFields(true);
        after?.();
    }

    #scrollToModelIfHidden(): void {
        const { ui } = this.#host;
        const model = optionalStudioChild(ui.fields, ':scope > [data-field="model"]', HTMLElement);
        this.#host.frame(() => {
            if (model === null || model.offsetTop + model.offsetHeight > ui.composerScroll.scrollTop + SCROLL_BACK_MARGIN) return;
            ui.composerScroll.scrollTo({ top: 0, behavior: isReducedAnimationScope(ui.composerScroll) ? 'auto' : 'smooth' });
        });
    }

    dispose(): void {
        this.#countChoices.dispose();
    }

    rerenderAll(after?: () => void): void {
        const { state, ui } = this.#host;
        const composer = studioRef(ui.fields, 'composer-host');
        const current = composer?.firstElementChild;
        const revision = ++this.#renderRevision;
        const retainsDraft = (): boolean => this.#renderedDraft === state.draft && ui.fields.dataset['mode'] === state.mode;
        const render = (): void => {
            if (revision !== this.#renderRevision) return;
            this.#switching = false;
            if (composer !== null) composer.inert = false;
            if (!this.#host.isCurrent()) return;
            if (composer !== null && retainsDraft()) {
                this.#syncPrompt(composer);
                this.refreshModelDependentFields(true);
            } else {
                this.renderFields(composer !== null);
                this.#hooks.renderBar();
            }
            after?.();
        };
        if (composer === null || !(current instanceof HTMLElement) || retainsDraft()) return render();
        this.#syncModel();
        this.#switching = true;
        composer.inert = true;
        this.#hooks.renderBar();
        if (!isPresenceExiting(current)) removeWithPresence(current);
        if (!deferUntilPresenceExitsSettle(current, render)) render();
    }
}

export { ComposerFieldsController };
