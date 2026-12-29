/* SoAI - Shared drawing editor toolbar and text actions [frontend/assets/ts/core/drawing/editorMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { renderLabelAttributes, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { renderDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { renderUiFontOptions } from '@core/ui/fontCatalog.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml, uiText } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { DRAWING_ACTIONS, type DrawingAction } from '@core/drawing/editorActions.ts';
import { DRAWING_TEXT_MAX_LENGTH } from '@core/drawing/DrawingDocument.ts';
import { DRAWING_TEXT_MAX_SIZE } from '@core/drawing/textPainter.ts';
import { DRAWING_COLORS, DRAWING_DEFAULT_COLOR, DRAWING_DEFAULT_TOOL, DRAWING_FONTS, DRAWING_SIZE_MAX, DRAWING_SIZE_MIN, DRAWING_TOOLS, requireDrawingTool, type DrawingColor, type DrawingColorId, type DrawingToolType } from '@core/drawing/drawingCatalog.ts';

const DRAWING_ICON_OPTIONS = Object.freeze({ size: 18, strokeWidth: 1.5 });
const DRAWING_FORM_PRESENCE = Object.freeze({ 'data-presence-control': true, 'data-presence-visual-only': true });
const DRAWING_SPECTRUM_IDS: ReadonlySet<DrawingColorId> = new Set(['red', 'orange', 'yellow', 'green', 'teal', 'blue', 'purple']);
const DRAWING_SPECTRUM_STOPS = DRAWING_COLORS.filter((color) => DRAWING_SPECTRUM_IDS.has(color.id)).map((color) => color.value);
const DRAWING_SPECTRUM = `conic-gradient(${[...DRAWING_SPECTRUM_STOPS, ...DRAWING_SPECTRUM_STOPS.slice(0, 1)].join(', ')})`;

const resolveDrawingToolLabel = (type: DrawingToolType): string => {
    if (type === 'pen') return i18n.t('chat.sketch.tools.pen');
    if (type === 'brush') return i18n.t('chat.sketch.tools.brush');
    if (type === 'highlighter') return i18n.t('chat.sketch.tools.highlighter');
    if (type === 'eraser') return i18n.t('chat.sketch.tools.eraser');
    if (type === 'line') return i18n.t('chat.sketch.tools.line');
    if (type === 'rectangle') return i18n.t('chat.sketch.tools.rectangle');
    return i18n.t('chat.sketch.tools.ellipse');
};

const resolveDrawingColorLabel = (id: DrawingColorId): string => {
    if (id === 'black') return i18n.t('chat.sketch.colors.black');
    if (id === 'grey') return i18n.t('chat.sketch.colors.grey');
    if (id === 'red') return i18n.t('chat.sketch.colors.red');
    if (id === 'orange') return i18n.t('chat.sketch.colors.orange');
    if (id === 'yellow') return i18n.t('chat.sketch.colors.yellow');
    if (id === 'green') return i18n.t('chat.sketch.colors.green');
    if (id === 'teal') return i18n.t('chat.sketch.colors.teal');
    if (id === 'blue') return i18n.t('chat.sketch.colors.blue');
    if (id === 'purple') return i18n.t('chat.sketch.colors.purple');
    return i18n.t('chat.sketch.colors.brown');
};

const renderIconButton = (options: { id: string; action: DrawingAction; iconName: IconName; label: string; className: string; attributes: Readonly<Record<string, string | boolean>> }): TrustedHtml => uiHtml`<button type="button" id="${uiAttr(options.id)}" class="ui-icon-button ${uiAttr(options.className)}" data-action="${uiAttr(options.action)}" data-presence-visual-only${uiAttributes(options.attributes)} ${renderLabelAttributes(options.label)}>${getIconSync(options.iconName, DRAWING_ICON_OPTIONS)}</button>`;

const DRAWING_TOOL_SEPARATOR = uiHtml`<span class="drawing-toolbar__separator" aria-hidden="true"${uiAttributes(DRAWING_FORM_PRESENCE)}></span>`;

const renderDrawingToolButtons = (modalId: string, selected: DrawingToolType = DRAWING_DEFAULT_TOOL, types?: readonly DrawingToolType[]): TrustedHtml => {
    const tools = types === undefined ? DRAWING_TOOLS : DRAWING_TOOLS.filter((tool) => types.includes(tool.type));
    return joinUiHtml(
        tools.map((tool, index) => {
            const button = renderIconButton({
                id: modalUiId(modalId, `tool-${tool.type}`),
                action: DRAWING_ACTIONS.SELECT_TOOL,
                iconName: tool.iconName,
                label: resolveDrawingToolLabel(tool.type),
                className: 'drawing-tool',
                attributes: { 'data-sketch-tool': tool.type, 'aria-pressed': String(tool.type === selected) }
            });
            const previous = tools[index - 1];
            return previous !== undefined && previous.section !== tool.section ? joinUiHtml([DRAWING_TOOL_SEPARATOR, button]) : button;
        })
    );
};

const renderColorSwatch = (color: DrawingColor): TrustedHtml => uiHtml`<button type="button" class="drawing-swatch" data-action="${uiAttr(DRAWING_ACTIONS.SELECT_COLOR)}" data-sketch-color="${uiAttr(color.value)}" data-presence-visual-only style="--drawing-swatch-color:${uiAttr(color.value)};" aria-pressed="${uiAttr(String(color.value === DRAWING_DEFAULT_COLOR))}" ${renderLabelAttributes(resolveDrawingColorLabel(color.id))}></button>`;

const renderColorSwatches = (adaptive: boolean): TrustedHtml => {
    if (!adaptive) return joinUiHtml(DRAWING_COLORS.map(renderColorSwatch));
    const columns = DRAWING_COLORS.length / 2;
    return joinUiHtml(
        DRAWING_COLORS.slice(0, columns).map((color, index) => {
            const bottom = DRAWING_COLORS[index + columns];
            return uiHtml`<div class="drawing-swatch-column" data-presence-visual-only>${renderColorSwatch(color)}${bottom ? renderColorSwatch(bottom) : EMPTY_UI_HTML}</div>`;
        })
    );
};

const renderDrawingHistoryButtons = (modalId: string, clear = false): TrustedHtml => {
    const attributes = { disabled: true, 'aria-disabled': 'true' };
    return joinUiHtml([renderIconButton({ id: modalUiId(modalId, 'undo'), action: DRAWING_ACTIONS.UNDO, iconName: 'undo', label: i18n.t('chat.sketch.undo'), className: 'drawing-history', attributes }), renderIconButton({ id: modalUiId(modalId, 'redo'), action: DRAWING_ACTIONS.REDO, iconName: 'redo', label: i18n.t('chat.sketch.redo'), className: 'drawing-history', attributes }), clear ? renderIconButton({ id: modalUiId(modalId, 'clear'), action: DRAWING_ACTIONS.CLEAR, iconName: 'delete', label: i18n.t('chat.sketch.clear'), className: 'drawing-history', attributes }) : EMPTY_UI_HTML]);
};

const renderSizeControl = (modalId: string, options: { token: string; size: number; maximum: number; label: string; preview: boolean }): TrustedHtml => {
    const id = modalUiId(modalId, options.token);
    return uiHtml`<div class="drawing-toolbar__group drawing-size"${uiAttributes(DRAWING_FORM_PRESENCE)}>
        ${options.preview ? uiHtml`<span id="${uiAttr(`${id}-preview`)}" class="drawing-size-preview" aria-hidden="true"></span>` : EMPTY_UI_HTML}
        <input type="range" id="${uiAttr(id)}" class="ui-range drawing-size-input" min="${uiAttr(String(DRAWING_SIZE_MIN))}" max="${uiAttr(String(options.maximum))}" step="1" value="${uiAttr(String(options.size))}" ${renderLabelAttributes(options.label)}>
        <output id="${uiAttr(`${id}-value`)}" class="drawing-size-value" for="${uiAttr(id)}">${uiText(String(options.size))}</output>
    </div>`;
};

const renderTextFontControl = (modalId: string): TrustedHtml => {
    const select = uiHtml`<select id="${uiAttr(modalUiId(modalId, 'text-font'))}" class="form-input" ${renderLabelAttributes(i18n.t('chat.characterMap.font'))}>${renderUiFontOptions(DRAWING_FONTS)}</select>`;
    return toTrustedUiHtml(renderDropdownSelectControl({ selectMarkup: select.html, shellClassName: 'drawing-font-picker', shellAttributes: DRAWING_FORM_PRESENCE }));
};

const renderDrawingToolbar = (modalId: string, options: { pan?: boolean; clear?: boolean; adaptivePalette?: boolean } = {}): TrustedHtml => {
    const colorId = modalUiId(modalId, 'color');
    const defaultSize = requireDrawingTool(DRAWING_DEFAULT_TOOL).defaultSize;
    return uiHtml`
        <div class="drawing-toolbar" data-presence-defaults>
            <div class="drawing-toolbar__panel" data-drawing-tools data-presence-visual-only>
                <div class="drawing-toolbar__group" role="group" aria-label="${uiAttr(i18n.t('chat.sketch.toolsLabel'))}" data-modal-localize="aria-label">${options.pan ? renderIconButton({ id: modalUiId(modalId, 'tool-pan'), action: DRAWING_ACTIONS.PAN, iconName: 'modal-expand', label: i18n.t('drawing.pan'), className: 'drawing-tool', attributes: { 'aria-pressed': 'false' } }) : EMPTY_UI_HTML}${renderDrawingToolButtons(modalId)}${renderIconButton({ id: modalUiId(modalId, 'tool-text'), action: DRAWING_ACTIONS.TEXT, iconName: 'character-map', label: i18n.t('drawing.text'), className: 'drawing-tool', attributes: {} })}</div>
                <div class="drawing-toolbar__group drawing-palette" role="group" aria-label="${uiAttr(i18n.t('chat.sketch.colorsLabel'))}" data-modal-localize="aria-label">
                    <div class="drawing-swatches">${renderColorSwatches(options.adaptivePalette === true)}</div>
                    <input type="color" id="${uiAttr(colorId)}" class="drawing-color-input" value="${uiAttr(DRAWING_DEFAULT_COLOR)}" style="--drawing-spectrum:${uiAttr(DRAWING_SPECTRUM)};"${uiAttributes(DRAWING_FORM_PRESENCE)} ${renderLabelAttributes(i18n.t('chat.sketch.customColor'))}>
                </div>
                ${renderSizeControl(modalId, { token: 'size', size: defaultSize, maximum: DRAWING_SIZE_MAX, label: i18n.t('chat.sketch.size'), preview: true })}
                <div class="drawing-toolbar__group drawing-toolbar__history">${renderDrawingHistoryButtons(modalId, options.clear)}</div>
            </div>
            <div class="drawing-toolbar__panel drawing-toolbar__text" data-drawing-text-tools data-presence-visual-only hidden inert>
                <div class="drawing-toolbar__group drawing-toolbar__text-fields">
                    ${renderIconButton({ id: modalUiId(modalId, 'text-add'), action: DRAWING_ACTIONS.ADD_TEXT, iconName: 'add', label: i18n.t('drawing.addText'), className: 'ui-variant-neutral', attributes: {} })}
                    <textarea class="form-input drawing-text-value" data-drawing-value dir="auto" rows="2" maxlength="${uiAttr(String(DRAWING_TEXT_MAX_LENGTH))}" placeholder="${uiAttr(i18n.t('drawing.textPlaceholder'))}" data-modal-localize="placeholder"${uiAttributes(DRAWING_FORM_PRESENCE)} ${renderLabelAttributes(i18n.t('drawing.text'))}></textarea>
                    ${renderTextFontControl(modalId)}
                    <input type="color" data-drawing-text-color class="drawing-color-input" style="--drawing-spectrum:${uiAttr(DRAWING_SPECTRUM)};"${uiAttributes(DRAWING_FORM_PRESENCE)} ${renderLabelAttributes(i18n.t('chat.sketch.customColor'))}>
                    ${renderSizeControl(modalId, { token: 'text-size', size: DRAWING_SIZE_MIN, maximum: DRAWING_TEXT_MAX_SIZE, label: i18n.t('drawing.textSize'), preview: false })}
                </div>
                <div class="drawing-toolbar__group drawing-toolbar__history">
                    ${renderIconButton({ id: modalUiId(modalId, 'text-cancel'), action: DRAWING_ACTIONS.CANCEL, iconName: 'close', label: i18n.t('common.cancel'), className: 'ui-variant-neutral', attributes: {} })}
                    ${renderIconButton({ id: modalUiId(modalId, 'text-done'), action: DRAWING_ACTIONS.DONE, iconName: 'check', label: i18n.t('drawing.done'), className: 'ui-variant-success', attributes: {} })}
                </div>
            </div>
            <div id="${uiAttr(modalUiId(modalId, 'status'))}" class="drawing-status" role="status" hidden></div>
        </div>
    `;
};

export { renderDrawingHistoryButtons, renderDrawingToolButtons, renderDrawingToolbar };
