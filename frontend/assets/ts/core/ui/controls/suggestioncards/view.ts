/* SoAI - Shared suggestion cards with overflow navigation [frontend/assets/ts/core/ui/controls/suggestioncards/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { scrollToInlineStart } from '@core/layout/direction.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { createCarouselNavButtonMarkup, OverflowNavController } from '@core/ui/controls/OverflowNav.ts';

interface SuggestionCard {
    readonly id: string;
    readonly title: string;
    readonly text: string;
    readonly icon: TrustedHtml;
}

interface SuggestionCardsOptions {
    readonly action: string;
    readonly listLabel: string;
    readonly cards: readonly SuggestionCard[];
}

const renderSuggestionCards = (options: SuggestionCardsOptions): TrustedHtml => {
    const left = toTrustedUiHtml(createCarouselNavButtonMarkup('left', 'ui-suggestion-nav'));
    const right = toTrustedUiHtml(createCarouselNavButtonMarkup('right', 'ui-suggestion-nav'));
    const cards = options.cards.map((card) => {
        const label = `${card.title}: ${card.text}`;
        return uiHtml`<button type="button" class="ui-suggestion-card" data-action="${uiAttr(options.action)}" data-suggestion-id="${uiAttr(card.id)}" data-suggestion-text="${uiAttr(card.text)}" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}"><span class="ui-suggestion-card-icon" aria-hidden="true">${card.icon}</span><span class="ui-suggestion-card-title" dir="auto">${card.title}</span><span class="ui-suggestion-card-text" dir="auto">${card.text}</span></button>`;
    });
    return uiHtml`<div class="ui-suggestion-carousel" data-presence-atomic>${left}<div class="ui-suggestion-row" role="group" aria-label="${uiAttr(options.listLabel)}">${joinUiHtml(cards)}</div>${right}</div>`;
};

const bindSuggestionCards = (container: Element, addEventListener: (target: EventTarget, type: string, listener: EventListener, options?: AddEventListenerOptions) => () => void, initialPosition: 'start' | 'center' = 'start'): OverflowNavController | null => {
    const row = dom.resolve('.ui-suggestion-row', container);
    const left = dom.resolve('.ui-suggestion-nav--left', container);
    const right = dom.resolve('.ui-suggestion-nav--right', container);
    if (!(row instanceof HTMLElement) || !(left instanceof HTMLElement) || !(right instanceof HTMLElement)) return null;
    if (initialPosition === 'center') scrollToInlineStart(row, Math.round(Math.max(row.scrollWidth - row.clientWidth, 0) / 2), 'instant');
    const controller = new OverflowNavController(row, left, right);
    controller.initialize(addEventListener);
    for (const button of [left, right]) {
        for (const animation of button.getAnimations()) {
            if (animation instanceof CSSTransition && (animation.transitionProperty === 'opacity' || animation.transitionProperty === 'visibility')) animation.finish();
        }
    }
    return controller;
};

export { bindSuggestionCards, renderSuggestionCards };
export type { SuggestionCard, SuggestionCardsOptions };
