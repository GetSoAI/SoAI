/* SoAI - Shared DOM select selection [frontend/assets/ts/core/dom/selectSelection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const syncSelectDefaultSelectedToCurrent = (select: HTMLSelectElement): void => {
    for (const option of select.options) {
        if (option.defaultSelected !== option.selected) option.defaultSelected = option.selected;
    }
};

const getSelectDefaultValue = (select: HTMLSelectElement): string => {
    for (const option of select.options) {
        if (option.defaultSelected) return option.value;
    }
    const selectedOption = select.options.item(select.selectedIndex);
    return selectedOption ? selectedOption.value : '';
};

const setSelectValueAndSyncDefault = (select: HTMLSelectElement, value: string): void => {
    select.value = value;
    syncSelectDefaultSelectedToCurrent(select);
};

const setSelectSelectedIndexAndSyncDefault = (select: HTMLSelectElement, selectedIndex: number): void => {
    select.selectedIndex = selectedIndex;
    syncSelectDefaultSelectedToCurrent(select);
};

export { getSelectDefaultValue, setSelectSelectedIndexAndSyncDefault, setSelectValueAndSyncDefault, syncSelectDefaultSelectedToCurrent };
