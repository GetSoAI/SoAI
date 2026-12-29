/* SoAI - Named sections for command menus [frontend/assets/ts/core/ui/commandMenuGroups.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';

const HEADINGS = ':scope > .command-menu__heading';
const GROUP_ATTRIBUTE = 'data-command-menu-group';
type GroupLabel = () => string;

const labels = new Map<string, GroupLabel>([
    ['view', () => i18n.t('common.view')],
    ['manage', () => i18n.t('settings.externalAccounts.shared.actions.manage')],
    ['selection', () => i18n.t('prompts.actions.selectionToggleLabel')],
    ['text-size', () => i18n.t('drawing.textSize')],
    ['system', () => i18n.t('power.groups.system')],
    ['chat', () => i18n.t('search.remote.conversationDescriptionGeneric')],
    ['compose', () => i18n.t('chat.configuration.mcp.tools')],
    ['voice', () => i18n.t('chat.configuration.voice.title')],
    ['edit', () => i18n.t('common.edit')],
    ['export', () => i18n.t('common.export')]
]);

export const clearCommandMenuHeadings = (menu: HTMLElement): void => {
    for (const heading of dom.resolveAll(HEADINGS, menu)) heading.remove();
};

export const syncCommandMenuHeadings = (menu: HTMLElement): void => {
    const headings = dom.resolveAll(HEADINGS, menu);
    const runs: { first: Element; label: GroupLabel | undefined; count: number }[] = [];
    for (const item of menu.children) {
        if (item.classList.contains('command-menu__heading') || item.matches('.u-hidden, .u-invisible, [hidden], [aria-hidden="true"]')) continue;
        const style = getComputedStyleStrict(item);
        if (style.display === 'none' || style.visibility === 'hidden') continue;
        const group = item.getAttribute(GROUP_ATTRIBUTE) ?? dom.resolve(`[${GROUP_ATTRIBUTE}]`, item)?.getAttribute(GROUP_ATTRIBUTE);
        const label = group ? labels.get(group) : undefined;
        const previous = runs.at(-1);
        if (previous && previous.label === label) previous.count += 1;
        else runs.push({ first: item, label, count: 1 });
    }

    let used = 0;
    for (const { first, label, count } of runs) {
        if (!label || count < 2 || runs.length === 1) continue;
        let heading = headings[used];
        if (!heading) {
            heading = menu.ownerDocument.createElement('div');
            heading.className = 'command-menu__heading';
            heading.setAttribute('role', 'heading');
            heading.setAttribute('aria-level', '3');
        }
        const text = label();
        if (heading.textContent !== text) heading.textContent = text;
        if (heading.nextElementSibling !== first) first.before(heading);
        used += 1;
    }
    for (const heading of headings.slice(used)) heading.remove();
};
