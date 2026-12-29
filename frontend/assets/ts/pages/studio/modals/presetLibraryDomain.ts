/* SoAI - Studio preset library definition [frontend/assets/ts/pages/studio/modals/presetLibraryDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioPresetSectionId } from '@core/api/contracts/studioPresetContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetLibraryDefinition, PresetSectionDefinition } from '@core/presets/library/contracts.ts';
import { STUDIO_PRESET_SCOPE } from '@core/presets/scopes.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { STUDIO_CONFIGURATION_MODAL } from '@pages/studio/modals/configurationModal.ts';

const STUDIO_PRESET_SECTION_DEFINITIONS: readonly PresetSectionDefinition<StudioPresetSectionId>[] = Object.freeze([
    { id: 'generation', label: () => i18n.t('studio.presets.sections.generation'), description: () => i18n.t('studio.presets.sectionDescriptions.generation') },
    { id: 'prompt', label: () => i18n.t('studio.presets.sections.prompt'), description: () => i18n.t('studio.presets.sectionDescriptions.prompt') },
    { id: 'upscale', label: () => i18n.t('studio.presets.sections.upscale'), description: () => i18n.t('studio.presets.sectionDescriptions.upscale') },
    { id: 'display', label: () => i18n.t('studio.presets.sections.display'), description: () => i18n.t('studio.presets.sectionDescriptions.display') }
]);

const STUDIO_PRESET_LIBRARY_DEFINITION: PresetLibraryDefinition<StudioPresetSectionId> = Object.freeze({
    modalId: STUDIO_CONFIGURATION_MODAL,
    diagnosticsModule: 'StudioPresetLibrary',
    operationPrefix: 'studio:presetLibrary',
    scope: STUDIO_PRESET_SCOPE,
    sections: STUDIO_PRESET_SECTION_DEFINITIONS,
    actions: Object.freeze({
        newPreset: STUDIO_ACTIONS.newPreset,
        apply: STUDIO_ACTIONS.applyPreset,
        replace: STUDIO_ACTIONS.replacePreset,
        rename: STUDIO_ACTIONS.renamePreset,
        remove: STUDIO_ACTIONS.removePreset,
        submitEditor: STUDIO_ACTIONS.submitPresetEditor,
        cancelEditor: STUDIO_ACTIONS.cancelPresetEditor,
        reviewEditor: STUDIO_ACTIONS.reviewPresetEditor,
        reset: STUDIO_ACTIONS.resetPresets
    }),
    messages: Object.freeze({
        resetMessage: () => i18n.t('studio.presets.resetMessage'),
        emptyDetail: () => i18n.t('studio.presets.emptyDetail'),
        createDescription: () => i18n.t('studio.presets.createDescription'),
        replaceDescription: () => i18n.t('studio.presets.replaceDescription'),
        applyConfirmMessage: (sections: string) => i18n.t('studio.presets.applyConfirmMessage', { sections }),
        appliedSummary: (sections: string) => i18n.t('studio.presets.appliedSummary', { sections }),
        appliedWithSkipped: (sections: string, count: number) => i18n.t('studio.presets.appliedWithSkipped', { sections, count }),
        skippedOnly: (count: number) => i18n.t('studio.presets.skippedOnly', { count }),
        noChanges: () => i18n.t('studio.presets.noChanges')
    })
});

export { STUDIO_PRESET_LIBRARY_DEFINITION };
