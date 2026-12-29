/* SoAI - Preset library search, editor name and section input bindings [frontend/assets/ts/core/presets/library/inputs.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { modalUiId } from '@core/modals/uiIds.ts';
import type { PresetLibraryDefinition } from '@core/presets/library/contracts.ts';

interface PresetLibraryInputTarget {
    updateSearch(value: string): void;
    updateEditorName(value: string): void;
    updateEditorSection(sectionId: string, selected: boolean): void;
}

const bindPresetLibraryInputs = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, root: HTMLElement, resolveTarget: () => PresetLibraryInputTarget, signal: AbortSignal): void => {
    const searchId = modalUiId(definition.modalId, 'preset-search');
    root.addEventListener(
        'input',
        (event) => {
            const input = event.target;
            if (!(input instanceof HTMLInputElement)) return;
            if (input.id === searchId) resolveTarget().updateSearch(input.value);
            else if (input.dataset['presetEditorName'] === 'true') resolveTarget().updateEditorName(input.value);
        },
        { signal }
    );
    root.addEventListener(
        'change',
        (event) => {
            const input = event.target;
            if (!(input instanceof HTMLInputElement) || input.type !== 'checkbox') return;
            const sectionId = input.dataset['presetSection'];
            if (sectionId !== undefined) resolveTarget().updateEditorSection(sectionId, input.checked);
        },
        { signal }
    );
};

export { bindPresetLibraryInputs };
export type { PresetLibraryInputTarget };
