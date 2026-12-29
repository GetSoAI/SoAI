/* SoAI - Chat feature inline activity header row [frontend/assets/ts/features/chat/message/messageview/inlineActivityHeaderRow.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import type { ActivityGroupSummary } from '@features/chat/message/messageview/types.ts';
import { i18n } from '@core/i18n/index.ts';
import { sliceUnicodeCodePoints, unicodeCodePointLength } from '@core/primitives/text.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { IconOptions } from '@core/ui/icons/iconservice/public.ts';
import type { InlineLoadingActivitySegment } from '@features/chat/message/messageSegments.ts';
import { STREAMED_PREVIEW_ATTRIBUTE_NAMES, stripTrailingPreviewDot } from '@features/chat/message/messageview/inlineActivityText.ts';

type InlineActivityHeaderTagName = 'div' | 'span';
type InlineActivityLeadingVariant = 'expander' | 'hourglass' | 'dot';

const INLINE_ACTIVITY_CLOSE_BUTTON_CLASS = 'ui-round-button ui-round-button--inline ui-round-button--modal-close inline-activity-close-button';
const INLINE_ACTIVITY_STOP_BUTTON_CLASS = 'ui-round-button ui-round-button--inline ui-round-button--stop inline-activity-stop-button';

interface InlineActivityHeaderDependencies {
    escapeAttribute: (value: string) => string;
    escapeHtml: (value: string) => string;
    getIconHtml: (name: IconName, options?: IconOptions) => string;
}

interface InlineActivityPreviewArguments {
    text: string;
    fileDetail?: boolean | undefined;
    rootAttributes?: string | undefined;
    rootClassName?: string | undefined;
    textAttributes?: string | undefined;
    hidden?: boolean | undefined;
}

interface InlineActivityStopButtonArguments {
    actionId: string;
    callId: string;
    assistantTurnAtMs: number;
    modelVariantIndex: number;
    label: string;
}

const renderInlineActivityLeadingIcon = (
    dependencies: InlineActivityHeaderDependencies,
    inputArguments: {
        variant: InlineActivityLeadingVariant;
        iconName: IconName;
        options: IconOptions;
        overlayText?: string | undefined;
        overlayAttributes?: string | undefined;
    }
): string => {
    const icon = dependencies.getIconHtml(inputArguments.iconName, inputArguments.options);
    const overlayText = inputArguments.overlayText ? inputArguments.overlayText.trim() : '';
    const overlayAttributes = inputArguments.overlayAttributes ? ` ${inputArguments.overlayAttributes.trim()}` : '';
    const overlayHtml = overlayText ? `<span class="inline-activity-leading-index"${overlayAttributes}>${dependencies.escapeHtml(overlayText)}</span>` : '';
    return `<span class="inline-activity-leading-icon" data-leading-variant="${dependencies.escapeAttribute(inputArguments.variant)}" aria-hidden="true">${overlayHtml}${icon}</span>`;
};

const renderInlineActivityIcon = (inputArguments: { innerHtml: string }): string => {
    return `<span class="inline-activity-icon" aria-hidden="true">${inputArguments.innerHtml}</span>`;
};

const renderInlineActivitySeparatorDot = (dependencies: InlineActivityHeaderDependencies, inputArguments?: { hidden?: boolean | undefined }): string => {
    const hiddenAttribute = inputArguments?.hidden ? ' hidden' : '';
    const icon = dependencies.getIconHtml('dot', { size: 10, strokeWidth: 1.5 });
    return `<span class="inline-activity-separator-dot" data-inline-activity-separator="true"${hiddenAttribute} aria-hidden="true">${icon}</span>`;
};

const renderInlineActivityPreview = (dependencies: InlineActivityHeaderDependencies, inputArguments: InlineActivityPreviewArguments): string => {
    const hiddenAttribute = inputArguments.hidden ? ' hidden' : '';
    const rootAttributes = inputArguments.rootAttributes ? ` ${inputArguments.rootAttributes.trim()}` : '';
    const rootClassName = inputArguments.rootClassName ? ` ${inputArguments.rootClassName.trim()}` : '';
    const textAttributes = inputArguments.textAttributes ? ` ${inputArguments.textAttributes.trim()}` : '';
    if (inputArguments.fileDetail) {
        const trailingStart = Math.max(0, unicodeCodePointLength(inputArguments.text) - 12);
        const leading = dependencies.escapeHtml(sliceUnicodeCodePoints(inputArguments.text, 0, trailingStart));
        const trailing = dependencies.escapeHtml(sliceUnicodeCodePoints(inputArguments.text, trailingStart));
        return `<span class="inline-activity-preview${rootClassName}"${hiddenAttribute}${rootAttributes}><span dir="ltr" class="inline-activity-preview-text" data-file-preview="true"${textAttributes}><span class="inline-activity-file-preview-leading">${leading}</span><span class="inline-activity-file-preview-trailing">${trailing}</span></span></span>`;
    }
    const previewText = stripTrailingPreviewDot(inputArguments.text);
    return `<span class="inline-activity-preview${rootClassName}"${hiddenAttribute}${rootAttributes}><span dir="auto" class="inline-activity-preview-text"${textAttributes}>${dependencies.escapeHtml(previewText)}</span></span>`;
};

const renderInlineActivityStreamedPreview = (dependencies: InlineActivityHeaderDependencies, inputArguments: { status: InlineLoadingActivitySegment['status']; visible: string; latest: string; revealAtMs?: number | undefined }): string => {
    const revealAtAttribute = inputArguments.revealAtMs === undefined ? '' : ` ${STREAMED_PREVIEW_ATTRIBUTE_NAMES.revealAt}="${dependencies.escapeAttribute(String(inputArguments.revealAtMs))}"`;
    const rootAttributes = `${STREAMED_PREVIEW_ATTRIBUTE_NAMES.root}="true"` + ` ${STREAMED_PREVIEW_ATTRIBUTE_NAMES.status}="${dependencies.escapeAttribute(inputArguments.status)}"` + ` ${STREAMED_PREVIEW_ATTRIBUTE_NAMES.visible}="${dependencies.escapeAttribute(inputArguments.visible)}"` + ` ${STREAMED_PREVIEW_ATTRIBUTE_NAMES.latest}="${dependencies.escapeAttribute(inputArguments.latest)}"` + revealAtAttribute;
    return renderInlineActivityPreview(dependencies, { text: inputArguments.visible, rootAttributes });
};

const renderInlineActivityStopButton = (dependencies: InlineActivityHeaderDependencies, inputArguments: InlineActivityStopButtonArguments | null): string => {
    if (inputArguments === null) {
        return '';
    }
    const icon = dependencies.getIconHtml('stop', { size: 14, strokeWidth: 1.5 });
    const className = dependencies.escapeAttribute(INLINE_ACTIVITY_STOP_BUTTON_CLASS);
    const actionAttr = dependencies.escapeAttribute(inputArguments.actionId);
    const callIdAttr = dependencies.escapeAttribute(inputArguments.callId);
    const assistantTurnAttr = dependencies.escapeAttribute(String(inputArguments.assistantTurnAtMs));
    const modelVariantAttr = dependencies.escapeAttribute(String(inputArguments.modelVariantIndex));
    const labelAttr = dependencies.escapeAttribute(inputArguments.label);
    return `<button type="button" class="${className}" data-presence-visual-only data-action="${actionAttr}" data-call-id="${callIdAttr}" data-assistant-turn-ts="${assistantTurnAttr}" data-model-variant-index="${modelVariantAttr}" aria-label="${labelAttr}" data-tooltip="${labelAttr}">${icon}</button>`;
};

const renderInlineActivityHeaderRow = (
    dependencies: InlineActivityHeaderDependencies,
    inputArguments: {
        tagName: InlineActivityHeaderTagName;
        leadingIconHtml: string;
        statusLedHtml: string;
        mainIconHtml: string;
        name: string;
        previewHtml: string;
        durationHtml: string;
        actionId?: string | undefined;
        callId?: string | undefined;
        requiresCallId?: boolean | undefined;
        toggleEnabled: boolean;
        separatorDotHidden?: boolean | undefined;
        group?: ActivityGroupSummary;
        stopButton?: InlineActivityStopButtonArguments | null | undefined;
    }
): string => {
    const actionAttributes = (() => {
        if (!inputArguments.toggleEnabled) {
            return '';
        }
        if (inputArguments.actionId && inputArguments.requiresCallId !== false && (!inputArguments.callId || !inputArguments.callId.trim())) {
            throw new Error('Inline activity toggle requires a call id.');
        }
        const action = inputArguments.actionId ? ` data-action="${dependencies.escapeAttribute(inputArguments.actionId)}"` : '';
        const callId = inputArguments.callId ? ` data-call-id="${dependencies.escapeAttribute(inputArguments.callId)}"` : '';
        return `${action}${callId}`;
    })();
    const attrs = inputArguments.toggleEnabled ? `${actionAttributes} aria-disabled="false"` : ' aria-disabled="true" data-toggle-disabled="true"';

    const preview = inputArguments.previewHtml.trim();
    const duration = inputArguments.durationHtml.trim();
    const badge = inputArguments.group ? `<span class="inline-activity-group-count ui-badge ui-badge--compact">${String(inputArguments.group.count)}</span>` : '';
    const separatorDot = preview ? renderInlineActivitySeparatorDot(dependencies, { hidden: inputArguments.separatorDotHidden }) : '';
    const stopButton = renderInlineActivityStopButton(dependencies, inputArguments.stopButton ?? null);
    const closeButton = (() => {
        if (!inputArguments.toggleEnabled || inputArguments.actionId !== CHAT_ACTIONS.TOGGLE_TOOL_ACTIVITY_ITEM) {
            return '';
        }
        const label = i18n.t('common.close');
        const icon = dependencies.getIconHtml('close', { size: 14, strokeWidth: 1.5 });
        return `<button type="button" class="${dependencies.escapeAttribute(INLINE_ACTIVITY_CLOSE_BUTTON_CLASS)}" data-presence-visual-only${actionAttributes} aria-label="${dependencies.escapeAttribute(label)}" data-tooltip="${dependencies.escapeAttribute(label)}">${icon}</button>`;
    })();

    const rawName = inputArguments.name.trim();
    const escapedName = rawName ? dependencies.escapeAttribute(rawName) : '';
    const titleAttr = escapedName ? ` data-tooltip="${escapedName}"` : '';
    const ariaLabelAttr = escapedName ? ` aria-label="${escapedName}"` : '';
    const groupAttributes = inputArguments.group ? ` role="button" tabindex="0" data-presence-morph="manual" aria-expanded="${String(inputArguments.group.expanded)}"` : '';
    const headerOpen = `<${inputArguments.tagName}${groupAttributes} class="inline-activity-header"${attrs}${titleAttr}${ariaLabelAttr}>`;
    const headerClose = `</${inputArguments.tagName}>`;
    return `${headerOpen}${inputArguments.leadingIconHtml}${inputArguments.statusLedHtml}${inputArguments.mainIconHtml}<span dir="auto" class="inline-activity-name">${dependencies.escapeHtml(inputArguments.name)}</span>${badge}${separatorDot}${preview}${duration}${stopButton}${closeButton}${headerClose}`;
};

export { renderInlineActivityHeaderRow, renderInlineActivityIcon, renderInlineActivityLeadingIcon, renderInlineActivityPreview, renderInlineActivityStreamedPreview };
export type { InlineActivityHeaderDependencies, InlineActivityLeadingVariant, InlineActivityStopButtonArguments };
