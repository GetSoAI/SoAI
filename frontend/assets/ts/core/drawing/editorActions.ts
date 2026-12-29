/* SoAI - Shared drawing editor actions [frontend/assets/ts/core/drawing/editorActions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createActionIdSet } from '@core/dom/actions/actionIdGuard.ts';

const DRAWING_ACTIONS = Object.freeze({
    SELECT_TOOL: 'drawing:select-tool',
    SELECT_COLOR: 'drawing:select-color',
    UNDO: 'drawing:undo',
    REDO: 'drawing:redo',
    CLEAR: 'drawing:clear',
    SAVE: 'drawing:save',
    PAN: 'drawing:pan',
    TEXT: 'drawing:text',
    ADD_TEXT: 'drawing:add-text',
    DELETE_TEXT: 'drawing:delete-text',
    DONE: 'drawing:done',
    CANCEL: 'drawing:cancel'
});

type DrawingAction = (typeof DRAWING_ACTIONS)[keyof typeof DRAWING_ACTIONS];
const { guard: isDrawingAction } = createActionIdSet<DrawingAction>(...Object.values(DRAWING_ACTIONS));

export { DRAWING_ACTIONS, isDrawingAction };
export type { DrawingAction };
