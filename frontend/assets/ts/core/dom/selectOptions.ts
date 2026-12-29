/* SoAI - Shared DOM select options [frontend/assets/ts/core/dom/selectOptions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { isArray } from '@core/typeGuards.ts';

interface SelectOptionDefinition {
    value: string;
    label: string;
    disabled?: boolean;
    selected?: boolean;
}

interface SelectOptionGroupDefinition {
    label: string;
    options: ReadonlyArray<SelectOptionDefinition>;
    disabled?: boolean;
}

type SelectEntryDefinition = SelectOptionDefinition | SelectOptionGroupDefinition;

const isSelectOptionGroupDefinition = (entry: SelectEntryDefinition): entry is SelectOptionGroupDefinition => {
    return 'options' in entry && isArray(entry.options);
};

type SelectEntryParent = HTMLSelectElement | HTMLOptGroupElement;

const entryKey = (node: Element): string | null => (node instanceof HTMLOptGroupElement ? `group:${node.label}` : node instanceof HTMLOptionElement ? `option:${node.value}` : null);

const syncOptionElement = (option: HTMLOptionElement, definition: SelectOptionDefinition): void => {
    if (option.value !== definition.value || !option.hasAttribute('value')) option.value = definition.value;
    if (option.textContent !== definition.label) option.textContent = definition.label;
    const disabled = definition.disabled === true;
    if (option.disabled !== disabled) option.disabled = disabled;
    const selected = definition.selected === true;
    if (option.defaultSelected !== selected) option.defaultSelected = selected;
    if (option.selected !== selected) option.selected = selected;
};

const reconcileSelectEntries = (parent: SelectEntryParent, entries: ReadonlyArray<SelectEntryDefinition>): void => {
    const documentRef = parent.ownerDocument;
    const reusable = new Map<string, Element[]>();
    for (const child of Array.from(parent.children)) {
        const key = entryKey(child);
        if (key === null) child.remove();
        else reusable.set(key, [...(reusable.get(key) ?? []), child]);
    }
    const take = (key: string): Element | null => reusable.get(key)?.shift() ?? null;
    entries.forEach((entry, index) => {
        let node: Element;
        if (isSelectOptionGroupDefinition(entry)) {
            const reused = take(`group:${entry.label}`);
            const group = reused instanceof HTMLOptGroupElement ? reused : documentRef.createElement('optgroup');
            if (group.label !== entry.label) group.label = entry.label;
            const disabled = entry.disabled === true;
            if (group.disabled !== disabled) group.disabled = disabled;
            reconcileSelectEntries(group, entry.options);
            node = group;
        } else {
            const reused = take(`option:${entry.value}`);
            const option = reused instanceof HTMLOptionElement ? reused : documentRef.createElement('option');
            syncOptionElement(option, entry);
            node = option;
        }
        const current = parent.children.item(index);
        if (current !== node) parent.insertBefore(node, current);
    });
    for (const stale of reusable.values()) for (const node of stale) node.remove();
};

const deferredLabels = new WeakMap<HTMLSelectElement, string>();

const getDeferredSelectLabels = (select: HTMLSelectElement): string => deferredLabels.get(select) ?? '';

const replaceSelectOptions = (select: HTMLSelectElement, entries: ReadonlyArray<SelectEntryDefinition>): void => {
    reconcileSelectEntries(select, entries);
    deferredLabels.delete(select);
};

const syncSelectChoices = (selects: readonly HTMLSelectElement[], options: readonly SelectOptionDefinition[], pageSize: number, signal: AbortSignal): void => {
    const labels = options.length > pageSize ? options.map((option) => option.label).join(' ') : '';
    const longest = labels ? options.reduce((previous, option) => (option.label.length > previous.label.length ? option : previous)) : null;
    for (const select of selects) {
        const value = select.value;
        const populate = (): void => {
            replaceSelectOptions(select, options);
            setSelectValueAndSyncDefault(select, value);
        };
        if (!longest || select === select.ownerDocument.activeElement) {
            populate();
            continue;
        }
        const selected = options.find((option) => option.value === value);
        replaceSelectOptions(select, selected && selected !== longest ? [selected, longest] : [longest]);
        setSelectValueAndSyncDefault(select, value);
        deferredLabels.set(select, labels);
        const activate = (): void => {
            if (deferredLabels.has(select)) populate();
        };
        for (const type of ['pointerdown', 'focus', 'click']) select.addEventListener(type, activate, { signal, once: true });
    }
};

export { getDeferredSelectLabels, replaceSelectOptions, syncSelectChoices };
export type { SelectEntryDefinition, SelectOptionDefinition, SelectOptionGroupDefinition };
