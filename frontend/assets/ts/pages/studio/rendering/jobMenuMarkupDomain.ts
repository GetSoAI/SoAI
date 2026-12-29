/* SoAI - Studio job command menu rows [frontend/assets/ts/pages/studio/rendering/jobMenuMarkupDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderPageActionButton } from '@core/routing/pages/basepagelayout/view.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { batchDeletable, batchDeletionTargets } from '@pages/studio/mappers/batchDomain.ts';
import { iconSlot } from '@pages/studio/rendering/studioMarkupDomain.ts';

type JobMenuCommand = 'detach' | 'delete' | 'cancel' | 'settings' | 'variations' | 'edit' | 'upscale' | 'compare' | 'copy' | 'download' | 'rename' | 'details' | 'files' | 'conversation';

const commandGroups: Partial<Record<JobMenuCommand, string>> = {
    settings: 'edit',
    variations: 'edit',
    edit: 'edit',
    upscale: 'edit',
    compare: 'edit',
    copy: 'export',
    download: 'export',
    files: 'export',
    rename: 'manage',
    details: 'manage',
    conversation: 'manage'
};

const renderJobMenuCommand = (command: JobMenuCommand, label: string, icon: IconName, disabled = false, description: string | null = null): TrustedHtml =>
    renderPageActionButton({
        type: 'button',
        content: uiHtml`${iconSlot(icon, 20)}<span data-button-text>${label}</span>`,
        variant: 'ui-variant-neutral',
        ariaLabel: label,
        attributes: { disabled, 'aria-description': description, 'data-action': STUDIO_ACTIONS.jobMenuItem, 'data-menu-command': command, 'data-command-menu-group': commandGroups[command] }
    });

const renderJobDeletionCommand = (jobs: readonly StudioJob[], canSubmit: boolean): TrustedHtml | null => (batchDeletionTargets(jobs).length ? renderJobMenuCommand('delete', jobs.length === 1 ? i18n.t('studio.job.delete') : i18n.t('studio.job.deleteBatch'), 'close', !canSubmit || !batchDeletable(jobs), !canSubmit ? i18n.t('studio.blocking.notAllowed') : null) : null);

export { renderJobDeletionCommand, renderJobMenuCommand };
