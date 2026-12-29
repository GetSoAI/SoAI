/* SoAI - Preset application with dirty-section confirmation [frontend/assets/ts/core/presets/library/apply.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresetRecord } from '@core/presets/contracts.ts';
import type { PresetConfigurationPort, PresetLibraryDefinition, PresetNotificationType } from '@core/presets/library/contracts.ts';
import { reportPresetActionFailure } from '@core/presets/library/mutations.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';

type PresetApplyOptions<SectionId extends string> = Readonly<{
    definition: PresetLibraryDefinition<SectionId>;
    owner: PresentationOwner;
    record: PresetRecord<SectionId>;
    configuration: PresetConfigurationPort<SectionId>;
    isSessionActive: () => boolean;
    show: (message: string, type: PresetNotificationType) => void;
}>;

const sectionNames = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, sectionIds: readonly SectionId[]): string =>
    definition.sections
        .filter((section) => sectionIds.includes(section.id))
        .map((section) => section.label())
        .join(', ');

const executePresetApply = async <SectionId extends string>(options: PresetApplyOptions<SectionId>): Promise<void> => {
    const { definition } = options;
    try {
        const dirty = options.configuration.dirtySections(options.record);
        const accepted = dirty.length === 0 || (await requireDialogsService().showConfirmation({ owner: options.owner, title: i18n.t('presets.library.applyConfirmTitle'), message: definition.messages.applyConfirmMessage(sectionNames(definition, dirty)), confirmText: i18n.t('presets.library.applyAction'), variant: 'warning' }));
        if (!accepted || !options.isSessionActive()) return;
        const result = await options.configuration.apply(options.record, options.isSessionActive);
        if (!result || !options.isSessionActive()) return;
        const appliedSections = sectionNames(definition, result.appliedSections);
        const skipped = result.skippedValues.length;
        const message = skipped > 0 ? (result.appliedSections.length > 0 ? definition.messages.appliedWithSkipped(appliedSections, skipped) : definition.messages.skippedOnly(skipped)) : !result.changed ? definition.messages.noChanges() : definition.messages.appliedSummary(appliedSections);
        options.show(message, skipped > 0 ? 'warning' : result.changed ? 'success' : 'info');
    } catch (error) {
        if (!options.isSessionActive()) {
            errorHandler.error(definition.diagnosticsModule, 'Preset apply failed', ensureError(error));
            return;
        }
        reportPresetActionFailure(definition.diagnosticsModule, error, 'Preset apply failed', 'apply', (message) => options.show(message, 'error'));
    }
};

export { executePresetApply };
