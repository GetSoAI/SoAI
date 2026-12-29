/* SoAI - Studio generate action availability and status [frontend/assets/ts/pages/studio/controllers/GenerateBarController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, removeWithPresence, setPresenceHidden } from '@core/animations/presence/public.ts';
import { setAriaBusy } from '@core/ui/controls/ariaBusy.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { canClearStudioComposer } from '@pages/studio/state/reconcileState.ts';
import { i18n } from '@core/i18n/index.ts';
import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioDraft, StudioMode } from '@pages/studio/contracts/sessionDomain.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { createMicrotaskScheduler } from '@core/primitives/microtaskScheduler.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { generateIconName, generateLabel, renderBarRow, renderPreparingStatus, shortcutLabel, summaryParts } from '@pages/studio/rendering/generateBarWidget.ts';
import { iconSlot } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { selectedOperation } from '@pages/studio/state/selectorsDomain.ts';
import { blockingReason, waitingReason } from '@pages/studio/state/validationDomain.ts';

interface GenerateBarHooks {
    revealed(): boolean;
    switching(): boolean;
    seedPending(): boolean;
    intaking(): boolean;
    generate(): void;
}

class GenerateBarController {
    readonly #host: StudioPageHost;
    readonly #hooks: GenerateBarHooks;
    #preparing: string | null = null;
    #queued: { readonly draft: StudioDraft; readonly mode: StudioMode; readonly prompt: string } | null = null;
    #sentRevision: number | null = null;
    #key = '';
    readonly #sendQueued = createMicrotaskScheduler(
        () => {
            if (this.#queued === null || !this.#host.canMutate()) return;
            if (this.#blocked() === null && this.#waiting() === null) this.#send();
            this.render();
        },
        { label: 'StudioGenerateQueued' }
    );

    constructor(host: StudioPageHost, hooks: GenerateBarHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    #blocked(): string | null {
        return this.#hooks.intaking() ? null : blockingReason(this.#host.state);
    }

    #waiting(): string | null {
        if (this.#preparing !== null) return this.#preparing;
        if (this.#hooks.seedPending()) return i18n.t('studio.status.submitting');
        return this.#hooks.intaking() ? i18n.t('studio.blocking.waitUpload') : waitingReason(this.#host.state, this.#hooks.switching());
    }

    #pending(): boolean {
        return this.#queued !== null || (this.#preparing !== null && this.#sentRevision === this.#host.state.draftSequence.value);
    }

    request(): void {
        if (this.#pending()) return;
        const blocked = this.#blocked();
        if (blocked !== null) this.#host.feedback.warning(blocked);
        else if (this.#waiting() === null) this.#send();
        else {
            const { draft, mode } = this.#host.state;
            this.#queued = { draft, mode, prompt: draft.prompt };
            this.#host.announce(i18n.t('studio.bar.queued'));
            this.render();
        }
    }

    withdraw(): boolean {
        if (this.#queued === null) return false;
        this.#queued = null;
        this.render();
        return true;
    }

    #send(): void {
        this.#queued = null;
        this.#sentRevision = this.#host.state.draftSequence.value;
        this.#hooks.generate();
    }

    #settleQueued(): void {
        const queued = this.#queued;
        if (queued === null) return;
        const { state } = this.#host;
        const blocked = this.#blocked();
        if (blocked !== null || state.draft !== queued.draft || state.mode !== queued.mode || state.draft.prompt !== queued.prompt) {
            this.#queued = null;
            this.#host.announce(blocked ?? '');
            return;
        }
        if (this.#waiting() === null) this.#sendQueued();
    }

    setPreparing(text: string | null): void {
        this.#preparing = text;
        this.render();
    }

    #button(): HTMLButtonElement | null {
        return optionalStudioChild(this.#host.ui.bar, '[data-studio-ref="generate"]', HTMLButtonElement);
    }

    #syncPreparing(): void {
        const bar = this.#host.ui.bar;
        const existing = optionalStudioChild(bar, '.studio-generate-bar-status', HTMLElement);
        const text = this.#queued === null ? this.#preparing : i18n.t('studio.bar.queued');
        if (text === null) {
            if (existing !== null && !isPresenceExiting(existing)) removeWithPresence(existing);
            return;
        }
        const status = existing ?? requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderPreparingStatus(text) });
        insertWithPresence(bar, status, bar.firstElementChild);
        updateStudioDisclosureText(studioRef(status, 'preparing-text'), text);
    }

    render(): void {
        this.#settleQueued();
        const { state, ui } = this.#host;
        const animate = this.#hooks.revealed();
        const canClear = state.preferences.showClearButton && canClearStudioComposer(state);
        setPresenceHidden(ui.clearComposer, !canClear, { animate: animate && state.preferences.showClearButton });
        setControlDisabledState(ui.clearComposer, !canClear || this.#hooks.switching());
        if (selectedOperation(state) === null) {
            setPresenceHidden(ui.generateBar, true, { animate });
            return;
        }
        const waiting = this.#waiting();
        const pending = this.#pending();
        const blocked = this.#blocked();
        const reason = blocked ?? (waiting === null ? null : `${waiting} · ${i18n.t('studio.bar.queued')}`);
        const [made, model] = summaryParts(state);
        const label = generateLabel(state);
        const shortcut = shortcutLabel(this.#host.isMac, state.preferences.enterGenerates);
        const disabled = pending || blocked !== null;
        const key = JSON.stringify([this.#preparing, pending, this.#queued !== null, made, model, label, reason, disabled, state.mode, shortcut]);
        if (key === this.#key) {
            setPresenceHidden(ui.generateBar, false, { animate });
            return;
        }
        const animateText = animate && !ui.generateBar.hidden && !isPresenceExiting(ui.generateBar);
        this.#key = key;
        this.#syncPreparing();
        let row = optionalStudioChild(ui.bar, '.studio-generate-bar-row', HTMLElement);
        if (row === null) {
            row = requireSingleRootElement({ documentRef: this.#host.documentRef, html: renderBarRow(state) });
            ui.bar.appendChild(row);
        }
        const summary = studioRef(row, 'summary');
        if (summary !== null) setTooltipText(summary, [made, model].filter(Boolean).join(' · '));
        updateStudioDisclosureText(studioRef(row, 'summary-made'), made, animateText);
        updateStudioDisclosureText(studioRef(row, 'summary-model'), model, animateText);
        updateStudioDisclosureText(studioRef(row, 'generate-label'), label, animateText);
        const iconHost = studioRef(row, 'generate-icon');
        const iconName = generateIconName(state);
        if (iconHost !== null && iconHost.dataset['icon'] !== iconName) {
            iconHost.dataset['icon'] = iconName;
            replaceChildrenFromTrustedHtml({ element: iconHost, html: iconSlot(iconName) });
        }
        const button = this.#button();
        setPresenceHidden(ui.generateBar, false, { animate });
        if (button === null) return;
        setAriaBusy(button, pending);
        syncAttributeValue(button, 'data-busy-spinner', pending ? 'overlay' : null);
        syncAttributeValue(button, 'aria-disabled', String(disabled));
        syncAttributeValue(button, 'data-toggle-disabled', blocked !== null && !pending ? 'true' : null);
        syncAttributeValue(button, 'aria-label', label);
        setTooltipText(button, reason ?? `${label} (${shortcut})`);
        syncAttributeValue(button, 'aria-describedby', reason === null ? null : 'studio-generate-reason');
        syncTextContent(ui.generateReason, reason ?? '');
    }
}

export { GenerateBarController };
