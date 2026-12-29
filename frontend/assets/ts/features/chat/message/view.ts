/* SoAI - Chat feature message rendering [frontend/assets/ts/features/chat/message/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { prepareStreamingMarkdown, type StreamingMarkdownPresentationOptions } from '@core/richtextrenderer/streamingMarkdownPresentation.ts';
import { isNumber } from '@core/typeGuards.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderAttachmentCards } from '@features/chat/message/messageview/attachmentSummaryCards.ts';
import { fileCard } from '@features/chat/chatuimanager/peopleAttachments.ts';
import { uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { formatMessageTimestamp, renderMessageActions, renderPeopleMessageActions } from '@features/chat/message/messageActionMarkup.ts';
import { type MessageSegment, type ChatMessage } from '@features/chat/message/messageSegments.ts';
import { CHAT_ICON_SIZE_XS } from '@features/chat/chatConstants.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { isThinkingRenderSegment } from '@features/chat/message/messageSegmentTypes.ts';
import { renderMessageError } from '@features/chat/message/messageview/renderCallDetails.ts';
import { renderInputFailureFeedback, renderMessageFeedback } from '@features/chat/message/messageview/renderMessageFeedback.ts';
import type { ConversationInputFailure } from '@core/api/contracts/chatQueueDraftContracts.ts';
import { renderMarkdownContent } from '@features/chat/message/messageview/renderMarkdown.ts';
import { resolveShouldCacheSettledAssistantBody } from '@features/chat/message/messageview/assistantBodyCachePolicy.ts';
import { renderSegments, renderTimelineMarkup } from '@features/chat/message/messageview/effects.ts';
import type { TimelineImageRenderer } from '@features/chat/message/messageTimelineRenderItems.ts';
import { renderAssistantGeneratedImageWidget } from '@features/chat/message/messageview/assistantGeneratedImageWidget.ts';
import { renderAssistantActivityWidgets } from '@features/chat/message/messageview/assistantActivityWidgets.ts';
import { createRenderFailurePresenter } from '@features/chat/message/messageview/renderFailurePresentation.ts';
import { createMainThreadChatMessageRenderHost } from '@features/chat/message/messageview/renderHost.ts';
import { renderInlineLoadingActivityGroup } from '@features/chat/message/messageview/renderInlineLoadingActivityGroup.ts';
import { resolveMessageDomId, resolveRoleClass } from '@features/chat/message/messageview/mappers.ts';
import { renderMessageHeaderRoleMarkup } from '@features/chat/message/messageview/renderMessageHeaderRoleMarkup.ts';
import { renderMessageTextContent } from '@features/chat/message/messageview/renderMessageTextContent.ts';
import type { ChatMessageRenderHost, MessageRenderOptions, RenderedMessageTextContent } from '@features/chat/message/messageview/types.ts';
import { isAssistantMessageRole } from '@features/chat/message/messageRole.ts';
import { renderChatMessageAvatarContainer, renderRoleBadgeText } from '@features/chat/message/chatMessageAvatarMarkup.ts';
import { buildMessageContentSegments } from '@features/chat/message/messageSegmentsFromContent.ts';
import { resolveContextCompactionBoundaryRenderModel } from '@features/chat/message/contextcompaction/renderModel.ts';
import { flattenTextFragments } from '@features/chat/message/messageTextFlattening.ts';
import type { ChatMessageRenderModel, PeopleMessageRenderModel } from '@features/chat/message/messageRenderModel.ts';
import { resolveAssistantSemanticIdentityKey } from '@features/chat/message/assistantMessageIdentity.ts';
import type { ChatMessageViewDependencies } from '@features/chat/message/messageViewContracts.ts';
import { injectAssistantBodyRootAttributes } from '@features/chat/message/assistantBodyRootAttributes.ts';
import { buildAssistantResponseMarkup } from '@features/chat/message/assistantResponseMarkup.ts';
import { renderChatPostRenderCapabilitiesAttribute } from '@features/chat/message/chatMessagePostRenderCapabilities.ts';

const renderMessageContent = (role: string, text: string, actions: string, extraClass: string, withHeader: boolean, attachments = ''): string => {
    const header = withHeader ? `<div class="message-header"><span class="message-role">${role}</span></div>` : '';
    return `<div class="message-content message-content--with-header glass-surface-strong glass-surface--no-shadow${extraClass}">${header}<div class="message-text">${text}</div>${attachments}${actions}</div>`;
};

class ChatMessageView {
    readonly #dependencies: ChatMessageViewDependencies;
    readonly #renderHost: ChatMessageRenderHost;
    readonly #renderFailurePresenter: ReturnType<typeof createRenderFailurePresenter>;

    constructor(dependencies: ChatMessageViewDependencies) {
        this.#dependencies = dependencies;
        this.#renderHost = createMainThreadChatMessageRenderHost({
            sanitizer: this.#dependencies.sanitizer,
            getCanonicalPlan: () => this.#dependencies.getCanonicalPlan(),
            getIcon: (name, options) => this.#dependencies.getIcon(name, options),
            getToolIconHtml: (toolName) => this.#dependencies.getToolIconHtml(toolName),
            isRichTextEnabled: () => this.#dependencies.presentationPreferences.isRichTextEnabled(),
            isCodeRecognitionEnabled: () => this.#dependencies.presentationPreferences.isCodeRecognitionEnabled(),
            isInlineMultimediaPreviewsEnabled: () => this.#dependencies.presentationPreferences.isInlineMultimediaPreviewsEnabled(),
            isShowActivitiesEnabled: () => this.#dependencies.presentationPreferences.isShowActivitiesEnabled(),
            getActivityDurationDisplayMode: () => this.#dependencies.presentationPreferences.getActivityDurationDisplayMode(),
            isCurrentConversationExecuting: () => {
                const conversationId = this.#dependencies.getCurrentConversationId();
                return conversationId !== null && this.#dependencies.isConversationExecuting(conversationId);
            }
        });
        this.#renderFailurePresenter = createRenderFailurePresenter({
            renderHost: this.#renderHost,
            handleError: (error, context, options) => this.#dependencies.handleError(error, context, options),
            renderPreservedContentOnlyMarkup: (message) => this.#renderPreservedContentOnlyMarkup(message),
            renderPreservedPlainTextMarkup: (message) => this.#renderPreservedPlainTextMarkup(message)
        });
    }

    escapeHtml(unsafe: string): string {
        return this.#dependencies.sanitizer.html(unsafe);
    }

    #isAssistantRole(message: ChatMessage): boolean {
        return isAssistantMessageRole(message);
    }

    escapeAttribute(value: string): string {
        return this.#dependencies.sanitizer.attribute(value);
    }

    #renderPreservedContentOnlyMarkup(message: ChatMessage): string {
        const hideDefaultImageLabel = !this.#isAssistantRole(message);
        const segments = buildMessageContentSegments(message.content);
        if (this.#isAssistantRole(message)) {
            return this.#renderTimelineSegmentsMarkup(segments);
        }
        return this.#renderSegmentsWithOptions(segments, { hideDefaultImageLabel, compactAttachmentCards: true, conversationId: this.#dependencies.getCurrentConversationId() });
    }

    #renderPreservedPlainTextMarkup(message: ChatMessage): string {
        const fragments = flattenTextFragments(message.content);
        const text = fragments.length > 0 ? fragments.join('') : '';
        const escaped = this.escapeHtml(text);
        const markup = `<p>${escaped.replace(/\n/g, '<br>')}</p>`;
        return this.#isAssistantRole(message) ? injectAssistantBodyRootAttributes(this.#renderHost, markup, 'render_failure_text:1', text) : markup;
    }

    shouldCacheSettledAssistantBody(message: ChatMessage): boolean {
        return resolveShouldCacheSettledAssistantBody({
            message,
            isShowActivitiesEnabled: this.#dependencies.presentationPreferences.isShowActivitiesEnabled(),
            collapsedState: this.#dependencies.getLoadingActivityCollapsedState(message)
        });
    }

    #renderMessageTextContent(message: ChatMessage, presentation: ChatMessageRenderModel['presentation'], segments: MessageSegment[] | null, forceSettledAssistantBody: boolean, conversationId: string | null = this.#dependencies.getCurrentConversationId()): RenderedMessageTextContent {
        return renderMessageTextContent(
            {
                nowMs: this.#renderHost.nowMs,
                isShowActivitiesEnabled: () => this.#dependencies.presentationPreferences.isShowActivitiesEnabled(),
                getCurrentConversationId: () => conversationId,
                resolveMessageContentSegments: (candidateMessage) => this.#dependencies.resolveMessageContentSegments(candidateMessage),
                getPreRenderedAssistantBodyHtml: (candidateMessage) => this.#dependencies.getPreRenderedAssistantBodyHtml(candidateMessage),
                getLoadingActivityCollapsedState: (candidateMessage) => this.#dependencies.getLoadingActivityCollapsedState(candidateMessage),
                renderSegmentsWithOptions: (renderSegments, options) => this.#renderSegmentsWithOptions(renderSegments, options),
                renderTimelineSegmentsMarkup: (renderSegments, collapseActivities) => this.#renderTimelineSegmentsMarkup(renderSegments, collapseActivities),
                renderAssistantBodyItem: (markup, key, signature) => injectAssistantBodyRootAttributes(this.#renderHost, markup, key, signature),
                renderAssistantActivityWidgets: (renderSegments) => renderAssistantActivityWidgets(this.#renderHost, renderSegments),
                resolveRenderableSegments: (renderSegments) => this.#resolveRenderableSegments(renderSegments),
                renderLoadingActivityGroup: (segment, inputArguments) => renderInlineLoadingActivityGroup(this.#renderHost, { segment, ...inputArguments }),
                renderMessageFeedbackMarkup: (message) => {
                    if (presentation.isActiveStreamingAssistant) return '';
                    return presentation.inputFailure ? renderInputFailureFeedback(this.#renderHost, presentation.inputFailure) : renderMessageFeedback(this.#renderHost, message);
                },
                handleMessageRenderError: (candidateMessage, error, context) => this.#renderFailurePresenter.renderWithPreservedContent(candidateMessage, error, context)
            },
            message,
            presentation,
            segments,
            forceSettledAssistantBody ? { forceSettledAssistantBody: true } : {}
        );
    }

    renderMessageTextContent(message: ChatMessage, presentation: ChatMessageRenderModel['presentation'], segments: MessageSegment[] | null = null): string {
        return this.#renderMessageTextContent(message, presentation, segments, false).html;
    }

    renderActiveStreamMessageTextContent(message: ChatMessage, presentation: ChatMessageRenderModel['presentation']): RenderedMessageTextContent {
        return this.#renderMessageTextContent(message, presentation, null, false);
    }

    #deletionContent(state: 'undoable' | 'committing', assistant: boolean): string {
        const committing = state === 'committing';
        const deletionStatus = this.escapeHtml(committing ? i18n.t('chat.message.deleting') : i18n.t('chat.message.deletionPending'));
        const disabledAttr = committing ? ' aria-disabled="true"' : '';
        const undoLabel = i18n.t('chat.message.actions.undoDelete');
        const undoLabelHtml = this.escapeHtml(undoLabel);
        const undoLabelAttr = this.escapeAttribute(undoLabel);
        const undoIconHtml = renderIconSlot(this.#dependencies.getIcon('undo', CHAT_ICON_SIZE_XS));
        const deleteNowLabel = i18n.t('chat.message.actions.delete');
        const deleteNowLabelAttr = this.escapeAttribute(deleteNowLabel);
        const deleteNowIconHtml = renderIconSlot(this.#dependencies.getIcon('close', CHAT_ICON_SIZE_XS));
        const deletionBody = `<strong class="message-deleted-badge" role="status">${deletionStatus}</strong><div class="message-deleted-actions"><button type="button" class="ui-button ui-button--sm ui-variant-neutral" data-action="delete-undo"${disabledAttr} aria-label="${undoLabelAttr}" data-tooltip="${undoLabelAttr}">${undoIconHtml}<span>${undoLabelHtml}</span></button><button type="button" class="ui-icon-button ui-variant-danger delete-message-now-btn" data-action="delete-now"${disabledAttr} aria-label="${deleteNowLabelAttr}" data-tooltip="${deleteNowLabelAttr}">${deleteNowIconHtml}</button></div>`;
        const deletionMarkup = `<div class="message-deletion">${deletionBody}</div>`;
        const deletionText = assistant ? buildAssistantResponseMarkup({ bodyHtml: injectAssistantBodyRootAttributes(this.#renderHost, deletionMarkup, 'pending-deletion', deletionBody) }) : deletionMarkup;
        return `<div class="message-content message-content--deleted glass-surface-strong glass-surface--no-shadow"><div class="message-text">${deletionText}</div></div>`;
    }
    #renderPeopleMessage({ deletionState, message, thread, viewer, avatar }: PeopleMessageRenderModel): TrustedHtml {
        const own = message.authorId === viewer.id;
        const author = own ? viewer.username : (thread.username ?? i18n.t('chat.people.deletedAccount'));
        const canDelete = thread.writable && own && message.deleted === null;
        const context = { escapeAttribute: (value: string) => this.escapeAttribute(value), escapeHtml: (value: string) => this.escapeHtml(value), getIcon: this.#dependencies.getIcon };
        const portrait = renderChatMessageAvatarContainer({ ...context, getIconHtml: (name, options) => this.#dependencies.getIcon(name, options).html, getAssistantAvatarUrl: () => null, getUserAvatarUrl: () => (own ? avatar : thread.peerAvatar), uploadable: own }, 'user', author);
        const role = renderRoleBadgeText(context, author);
        const actions = renderPeopleMessageActions(context, message.created, Boolean(message.body) && !message.deleted, canDelete);
        const body = uiText(message.deleted ? i18n.t('chat.people.deletedMessage') : message.body);
        const content = deletionState ? this.#deletionContent(deletionState, false) : renderMessageContent(role, body.html, actions, '', true, message.files.length ? renderAttachmentCards(this.#renderHost, message.files, (file) => fileCard(file, false).html) : '');
        return uiHtml`<div class="chat-message user people-message" data-id="${uiAttr(message.id)}" data-own="${uiAttr(String(own))}" data-position="${uiAttr(message.position)}">${toTrustedUiHtml(portrait + content)}</div>`;
    }

    renderMessage(model: ChatMessageRenderModel | PeopleMessageRenderModel, assistantModel: { modelId: string; typeLabel: string | null } | null): TrustedHtml {
        if ('thread' in model) return this.#renderPeopleMessage(model);
        const message = model.message;
        const conversationId = model.conversationId;
        const index = model.index;
        const role = model.presentation.normalizedRole;

        if (!isNumber(message.timestamp)) {
            throw new Error('Chat message is missing timestamp');
        }
        const messageTimestamp = message.timestamp;
        const timestamp = formatMessageTimestamp(messageTimestamp);
        const messageDomId = resolveMessageDomId(message, index);
        const senderLabel = this.#dependencies.getMessageSenderLabel(message, role);
        const compactionBoundary = resolveContextCompactionBoundaryRenderModel(message);
        const isCompactionBoundary = compactionBoundary.isBoundary;
        const comparisonTurn = model.comparisonTurn;
        const comparisonRootAttributes = comparisonTurn
            ? (() => {
                  const assistantTurnAttr = this.escapeAttribute(String(comparisonTurn.assistantTurnTimestamp));
                  const variantAttr = this.escapeAttribute(String(comparisonTurn.modelVariantIndex));
                  const totalAttr = this.escapeAttribute(String(comparisonTurn.variantCount));
                  const activeAttr = this.escapeAttribute(String(comparisonTurn.activeVariantIndex));
                  const comparisonState = comparisonTurn.invalidReason === null ? 'valid' : 'invalid';
                  const invalidReason = comparisonTurn.invalidReason;
                  const invalidReasonAttribute = invalidReason === null ? '' : ` data-comparison-turn-error="${this.escapeAttribute(invalidReason)}"`;
                  return ` data-assistant-turn-ts="${assistantTurnAttr}" data-model-variant-index="${variantAttr}" data-comparison-variant-total="${totalAttr}" data-comparison-active-variant-index="${activeAttr}" data-comparison-turn-state="${comparisonState}"${invalidReasonAttribute}`;
              })()
            : '';
        const isInvalidComparisonTurn = comparisonTurn !== null && comparisonTurn.invalidReason !== null;

        const roleClass = resolveRoleClass(role);
        const messageClassSuffix = `${roleClass ? ` ${roleClass}` : ''}${compactionBoundary.rootClassName}`;
        const assistantSemanticIdentityAttributes = message.role === 'assistant' ? ` data-assistant-semantic-id="${this.escapeAttribute(resolveAssistantSemanticIdentityKey(message, 'Chat message render'))}"` : '';
        const avatarContainerHtml = isCompactionBoundary
            ? ''
            : renderChatMessageAvatarContainer(
                  {
                      escapeAttribute: (value) => this.escapeAttribute(value),
                      escapeHtml: (value) => this.escapeHtml(value),
                      getAssistantAvatarUrl: () => this.#dependencies.avatars.getAssistantAvatarUrl(),
                      getUserAvatarUrl: () => this.#dependencies.avatars.getUserAvatarUrl(),
                      getIconHtml: (name, options) => this.#dependencies.getIcon(name, options).html
                  },
                  role,
                  senderLabel
              );

        if (model.presentation.deletionState !== null) {
            const deletedMessageMarkup = avatarContainerHtml + this.#deletionContent(model.presentation.deletionState, this.#isAssistantRole(message));
            return toTrustedUiHtml(`<div class="chat-message${messageClassSuffix}" data-id="${this.escapeAttribute(messageDomId)}"${assistantSemanticIdentityAttributes}${comparisonRootAttributes}${renderChatPostRenderCapabilitiesAttribute('')}>${deletedMessageMarkup}</div>`);
        }

        const renderedContent = isInvalidComparisonTurn ? null : this.#renderMessageTextContent(message, model.presentation, null, model.forceSettledAssistantBody === true, conversationId);
        const textHtml = renderedContent === null ? buildAssistantResponseMarkup({ bodyHtml: renderMessageError(this.#renderHost, i18n.t('chat.comparison.invalidTurn'), null) }) : renderedContent.html;
        const actionsHtml = !compactionBoundary.renderActions
            ? ''
            : renderMessageActions(
                  {
                      escapeHtml: (value) => this.escapeHtml(value),
                      escapeAttribute: (value) => this.escapeAttribute(value),
                      getIcon: (name, options) => this.#dependencies.getIcon(name, options),
                      isConversationExecuting: (conversationId) => this.#dependencies.isConversationExecuting(conversationId),
                      getCurrentConversationId: () => conversationId,
                      getCurrentRunningActivitySnapshot: () => this.#dependencies.getCurrentRunningActivitySnapshot(),
                      resolveAssistantResponseDuration: (candidateMessage, nowMs) => this.#dependencies.resolveAssistantResponseDuration(candidateMessage, nowMs),
                      resolveRunningActivitySummaryForMarkup: (candidateMessage, nowMs) => this.#dependencies.resolveRunningActivitySummaryForMarkup(candidateMessage, nowMs)
                  },
                  message,
                  timestamp,
                  model.presentation,
                  isInvalidComparisonTurn ? 'invalid_comparison_turn' : isCompactionBoundary ? 'compaction_boundary' : 'default',
                  { forceSettledAssistantActions: model.forceSettledAssistantActions === true },
                  renderedContent?.resolvedSegments ?? []
              );

        const headerRoleHtml = isCompactionBoundary
            ? ''
            : renderMessageHeaderRoleMarkup(
                  {
                      escapeHtml: (value) => this.escapeHtml(value),
                      escapeAttribute: (value) => this.escapeAttribute(value),
                      getIconHtml: (name, options) => this.#dependencies.getIcon(name, options).html,
                      nowMs: this.#renderHost.nowMs,
                      resolveAssistantResponseDuration: (candidateMessage, nowMs) => this.#dependencies.resolveAssistantResponseDuration(candidateMessage, nowMs),
                      getActivityDurationDisplayMode: this.#renderHost.getActivityDurationDisplayMode
                  },
                  {
                      role,
                      senderLabel,
                      messageModelId: assistantModel?.modelId ?? null,
                      modelTypeLabel: assistantModel?.typeLabel ?? null,
                      comparisonTurn,
                      message
                  }
              );
        const messageMarkup = avatarContainerHtml + renderMessageContent(headerRoleHtml, textHtml, actionsHtml, compactionBoundary.contentClassName, !isCompactionBoundary);
        return toTrustedUiHtml(`<div class="chat-message${messageClassSuffix}" data-id="${this.escapeAttribute(messageDomId)}"${assistantSemanticIdentityAttributes}${comparisonRootAttributes}${renderChatPostRenderCapabilitiesAttribute(textHtml)}>${messageMarkup}</div>`);
    }

    #resolveRenderableSegments(segments: MessageSegment[]): MessageSegment[] {
        return this.#dependencies.presentationPreferences.isThinkingFeatureEnabled() ? segments : segments.filter((segment) => Boolean(segment && !isThinkingRenderSegment(segment)));
    }

    #renderSegmentsWithOptions(segments: MessageSegment[], options: MessageRenderOptions = {}): string {
        return renderSegments(this.#renderHost, this.#resolveRenderableSegments(segments), options);
    }

    #renderTimelineSegmentsMarkup(segments: MessageSegment[], collapseActivities = false): string {
        return renderTimelineMarkup(this.#renderHost, this.#resolveRenderableSegments(segments), { groupSimilarActivities: this.#dependencies.presentationPreferences.isActivityGroupingEnabled(), sortableTextTables: true, imageWidgets: true, collapseActivities });
    }

    renderSegments(segments: MessageSegment[], options: MessageRenderOptions = {}): string {
        return this.#renderSegmentsWithOptions(segments, options);
    }

    readonly renderGeneratedImageWidget: TimelineImageRenderer = (segment, image) => renderAssistantGeneratedImageWidget(this.#renderHost, segment, image);

    renderMarkdownContent(content: string, options: { sortableTables?: boolean } = {}): string {
        return renderMarkdownContent(this.#renderHost, content, options);
    }

    renderStreamingMarkdownContent(content: string, options?: StreamingMarkdownPresentationOptions): string {
        const prepared = this.#renderHost.isRichTextEnabled() ? prepareStreamingMarkdown(content, options?.holdAmbiguousHeader ?? false) : { source: content, pendingHeader: null };
        options?.onPendingHeader(prepared.pendingHeader);
        return prepared.source.trim() ? renderMarkdownContent(this.#renderHost, prepared.source, { tableMode: 'streaming' }) : '';
    }

    renderInputFailure(failure: ConversationInputFailure): TrustedHtml {
        return toTrustedUiHtml(renderInputFailureFeedback(this.#renderHost, failure));
    }
}

export { ChatMessageView };
